"""Plan and execute explicit argv commands with serialized writes and run receipts."""
from contextlib import contextmanager
import datetime
import fcntl
import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import time
from .registry import order, supported
from .ui import Console
from .process import elapsed, stream_command
from .privilege import sudo_session

READ_ONLY = {'list', 'check', 'status', 'logs', 'plan', 'show'}
# A GUI can remain open indefinitely. Launching it must neither hold the
# installation lock nor be blocked by another application's open window.
UNLOCKED_ACTIONS = READ_ONLY | {'open'}


def command(spec, action, args, repo, root, platform):
    values = {'python': sys.executable, 'repo': str(repo), 'component': str(spec['_directory']),
              'root': str(root), 'platform': platform}
    entry = spec.get('entrypoints', {}).get(platform, spec['entrypoint'])
    if action == 'upgrade' and spec.get('_legacy_upgrade'):
        action = 'update'
    return [part.format(**values) for part in entry] + [action, *args]


def plan(components, name, action, args, repo, root, platform, dependencies=True):
    if name not in components:
        raise RuntimeError('Unknown component: ' + name)
    spec = components[name]
    if action not in spec['actions']:
        raise RuntimeError(name + ': unsupported action ' + action)
    if action == 'update':
        raise RuntimeError('只读更新检查由 updates 模块处理')
    if spec.get('kind') == 'group':
        if args:
            raise RuntimeError(name + ' ' + action + ' takes no targets or member-specific options')
        if not supported(spec, action, platform):
            raise RuntimeError(f'{name} {action} is not supported on {platform}')
        # Expand before execution: one lock/log, accurate --plan, and each member
        # receives upgrade/check/list itself instead of becoming an install dependency.
        steps, seen = [], set()
        for member in spec['members']:
            for step in plan(components, member, action, [], repo, root, platform, dependencies):
                key = (step['component'], step['action'], tuple(step['command']))
                if key not in seen:
                    steps.append(step)
                    seen.add(key)
        return steps
    names = order(components, [name]) if dependencies and action in ('install', 'upgrade') else [name]
    steps = []
    providers = set()
    for item in names:
        operation = action if item == name else 'install'
        component = components[item]
        if operation not in component['actions'] or not supported(component, operation, platform):
            raise RuntimeError(f'{item} {operation} is not supported on {platform}')
        if operation in ('install', 'upgrade'):
            installation = component.get('install', {})
            needed = [installation.get('provider')] + installation.get('providers', []) + installation.get('providers_by_platform', {}).get(platform, [])
            for provider in needed:
                if provider not in ('pixi', 'uv') or provider in providers: continue
                providers.add(provider)
                steps.append(dict(component='providers', action='install',
                                  command=command(components['providers'], 'install', [provider], repo, root, platform)))
        arguments = args if item == name else []
        steps.append(dict(component=item, action=operation,
                          command=command(component, operation, arguments, repo, root, platform)))
    return steps


class OperationBusy(RuntimeError):
    """A different Workbench operation is holding the installation lock."""


@contextmanager
def lock(root):
    path = root / 'data/workbench/operation.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OperationBusy('Another workbench operation is running.')
        yield


def execute(steps, repo, root, platform, *, precondition=None):
    console = Console()
    env = dict(os.environ, SOFTWARE_HOME=str(root), SOFTWARE_USER_HOME=str(root),
               WORKBENCH_HOME=str(repo), PROFILE_PLATFORM=platform, PROFILE_PYTHON=sys.executable,
               PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    for variable, relative in [('UV_TOOL_DIR', 'data/uv/tools'), ('UV_TOOL_BIN_DIR', 'bin'),
                               ('UV_PYTHON_INSTALL_DIR', 'data/uv/python'), ('UV_CACHE_DIR', 'cache/uv'),
                               ('PIXI_CACHE_DIR', 'cache/pixi')]:
        env[variable] = str(root / relative)
    env['PYTHONPATH'] = str(repo / 'lib') + os.pathsep + env.get('PYTHONPATH', '')
    env['PATH'] = str(root / 'bin') + os.pathsep + env.get('PATH', os.defpath)
    if platform == 'macos': env['PATH'] = str(root / 'bin') + ':/opt/homebrew/bin:/usr/local/bin:' + env['PATH']
    # LAN controls have their own short lock. Do not log target IPs or queue
    # a privacy request behind a long-running subscription download.
    if all(step['action'] in UNLOCKED_ACTIONS or
           (step['component'], step['action']) == ('mihomo', 'lan') for step in steps):
        codes = []
        for index, step in enumerate(steps, 1):
            if len(steps) > 1:
                console.status(f'{index}/{len(steps)}', step['component'] + ' ' + step['action'], 'key')
            code = subprocess.run(step['command'], env=env).returncode
            codes.append(code)
            if step['action'] == 'check' and '--json' not in step['command']:
                console.status('OK' if code == 0 else 'PENDING' if code == 2 else 'FAIL',
                               step['component'] + ' check', 'ok' if code == 0 else 'warn' if code == 2 else 'error')
        return max((code if code >= 0 else 128 - code for code in codes), default=0)
    if os.geteuid() == 0:
        raise RuntimeError('Run as the target user; platform installers request sudo only where needed.')
    deferred = [step for step in steps if step.get('deferred_reason')]
    deferred_components = {step['component'] for step in deferred}
    with lock(root):
        if precondition is not None:
            precondition()
        return execute_locked(steps, repo, root, platform, env, console, deferred, deferred_components)


def step_label(step):
    name = step['component']
    if name in ('providers', 'mihomo', 'emacs') and step['command'][-1] in (
            'uv', 'pixi', 'subscription', 'core', 'ui', 'runtime', 'packages', 'service'):
        return name + ' ' + step['command'][-1]
    return name


def execute_locked(steps, repo, root, platform, env, console, deferred, deferred_components):
    count = sum(step['action'] == 'upgrade' for step in steps)
    upgrading = bool(count)
    pending_restarts = set()
    compact = upgrading and env.get('WB_VERBOSE') != '1'
    if compact:
        console.heading(f'升级 {count} 项')
    number = 0
    with sudo_session([step for step in steps if not step.get('deferred_reason')], platform, root):
        stamp = datetime.datetime.now().astimezone().strftime('%Y%m%d-%H%M%S-%f')
        directory = root / 'data/workbench/runs'
        directory.mkdir(parents=True, exist_ok=True)
        receipt = directory / (stamp + '.json')
        log = root / 'logs' / ('workbench-' + stamp + '.log')
        log.parent.mkdir(parents=True, exist_ok=True)
        record = dict(schema=1, platform=platform, started_at=stamp, status='running', log=str(log), steps=[])
        def save():
            temporary = receipt.with_suffix('.tmp')
            temporary.write_text(json.dumps(record, indent=2) + '\n')
            temporary.replace(receipt)
        save()
        started_run = time.monotonic()
        if upgrading:
            env['HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK'] = '1'
            if not compact:
                console.print(console.style(f'  日志  {log}', 'dim'))
        else:
            console.table([('安装日志', log)])
        if deferred:
            console.status('PENDING', '以下任务需在 Deck 本机 Konsole 执行；本次继续其余步骤：', 'warn')
            console.table([('本机执行', shlex.join(step['manual_command'])) for step in deferred])
        try:
            with log.open('w') as stream:
                log.chmod(0o600)
                for index, step in enumerate(steps, 1):
                    activity = None
                    if upgrading:
                        verb = {'upgrade': '升级', 'install': '准备依赖', 'apply': '部署', 'check': '验证'}.get(
                            step['action'], step['action'])
                        label = step_label(step)
                        if step['action'] == 'upgrade':
                            number += 1
                        activity = f'{verb} {label}'
                        if step['action'] == 'upgrade':
                            activity = f'[{number}/{count}] ' + activity
                        if not compact:
                            console.heading(f'{verb} {label}  ' + console.style(f'[{index}/{len(steps)}]', 'dim'))
                    else:
                        console.status(f'{index}/{len(steps)}', step['component'] + ' ' + step['action'], 'key')
                    # Do not store arbitrary arguments: they may contain private URLs/tokens.
                    progress = dict(component=step['component'], action=step['action'], status='running')
                    record['steps'].append(progress); save()
                    if step.get('deferred_reason'):
                        progress.update(status='deferred', reason=step['deferred_reason'],
                                        manual_command=step['manual_command'])
                        save()
                        message = step['component'] + ' ' + step['action'] + '：' + step['deferred_reason']
                        console.status('DEFER', message, 'warn')
                        stream.write('[DEFER] ' + message + '\n'); stream.flush()
                        continue
                    started = time.monotonic()
                    if upgrading:
                        stream.write(f"[STEP {index}/{len(steps)}] {label} {step['action']}\n")
                        stream.flush()
                    try:
                        code = stream_command(step['command'], env=env, log=stream,
                                              label=step['component'] + ' ' + step['action'],
                                              compact=compact and step['component'] != 'self-upgrade',
                                              activity=activity)
                    except BaseException as error:
                        stream.write(f'\n[INTERRUPTED] {type(error).__name__} elapsed={time.monotonic()-started:.2f}s\n')
                        raise
                    duration = time.monotonic() - started
                    if upgrading:
                        stream.write(f'[EXIT] {label} code={code} elapsed={duration:.2f}s\n')
                        stream.flush()
                    progress.update(returncode=code, status='ok' if code == 0 else 'pending' if code == 2 else 'failed',
                                    elapsed_seconds=round(duration, 2))
                    save()
                    if upgrading and not code:
                        if not compact or step['action'] == 'upgrade':
                            timing = elapsed(duration) if duration >= 1 else '<1秒'
                            console.print(console.style('  ✔ ', 'ok') + label + console.style('  ' + timing, 'dim'))
                    else:
                        console.status('OK' if code == 0 else 'PENDING' if code == 2 else 'FAIL',
                                       step['component'] + ' ' + step['action'] + f'（{elapsed(duration)}）',
                                       'ok' if code == 0 else 'warn' if code == 2 else 'error')
                    if code:
                        # The files are installed. A busy app can wait without
                        # blocking independent upgrades or their verification.
                        if (code == 2 and upgrading
                                and step['component'] in ('crossdesk', 'ollama')
                                and step['action'] in ('upgrade', 'check')):
                            pending_restarts.add(step['component'])
                            continue
                        if code == 2 and step['action'] == 'check' and step['component'] in deferred_components:
                            progress['status'] = 'pending'; save()
                            continue
                        record['status'] = 'pending' if code == 2 else 'failed'; save()
                        console.print('已停止。请检查上方输出和日志。')
                        console.table([('日志', log)])
                        return code
            if pending_restarts or deferred:
                record['status'] = 'pending'; save()
                if pending_restarts:
                    console.status('PENDING', '待重启或核实运行版本  ' + '、'.join(sorted(pending_restarts)), 'warn')
                    console.table([('日志', log)])
                if deferred:
                    completed = sum(step['status'] == 'ok' for step in record['steps'])
                    console.status('PENDING', f'{completed} 个步骤完成，{len(deferred)} 个任务仍需在 Deck 本机执行', 'warn')
                    console.table([('本机执行', shlex.join(step['manual_command'])) for step in deferred])
                console.table([('运行记录', receipt)])
                return 2
            record['status'] = 'ok'; save()
            if compact:
                verified = '，验证通过' if any(s['action'] == 'check' for s in steps) else ''
                console.heading(f'完成 {count} 项{verified}  ·  {elapsed(time.monotonic() - started_run)}')
                return 0
            if upgrading:
                console.heading('升级完成')
                console.print(f'  已处理 {count} 项，共 {len(steps)} 步，用时 {elapsed(time.monotonic() - started_run)}')
            else:
                console.status('DONE', str(len(steps)) + ' 个步骤完成', 'ok')
            console.table([('运行记录', receipt)])
            return 0
        except BaseException:
            record['status'] = 'interrupted'; save()
            raise
