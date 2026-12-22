"""A read-only status snapshot and a small allowlist of existing Workbench actions."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shlex
import subprocess as sp
import sys

from macos_management import NAMES, CONTROLS, application, state, snapshot, center

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SOURCE = REPO / 'commands/menubar/Workbench.m'
MENU_NAMES = tuple(key for key in NAMES if key != 'menubar')


def revision():
    digest = hashlib.sha256()
    for path in (Path(__file__), HERE / 'macos_menu_app.py', HERE / 'macos_management.py',
                 HERE / 'macos_agents.py', SOURCE, SOURCE.with_name('Management.m')):
        digest.update(path.read_bytes())
    digest.update(plistlib.dumps(update_catalog()))
    digest.update(str(REPO).encode())
    return digest.hexdigest()[:12]


def wb(root):
    python = root / 'bin/python3'
    return [str(python) if python.is_file() else sys.executable, '-B', str(REPO / 'bin/workbench'),
            '--prefix', str(root)]


def command(root, name, action):
    if name == 'gamepad' and action in ('pause', 'resume', 'edit'):
        return [*wb(root), name, action]
    if name not in NAMES or action not in (*CONTROLS, 'open', 'enable', 'disable'):
        raise ValueError('不支持的菜单操作')
    return [*wb(root), 'services', action, name]


def update_catalog():
    """Only package fixed WB arguments from built-ins, never local extensions or reports."""
    from config_data import specifications
    from workbench.data import CATEGORIES
    from workbench.registry import NAME, supported

    items = []

    def component(name, title, group='', targets=(('', ''),), warning=''):
        entries = []

        def entry(label, args, kind):
            entries.append(dict(title=label, args=args, kind=kind,
                                warning=warning if kind == 'upgrade' else '',
                                script='wb-' + '-'.join(arg.lstrip('-') for arg in args)))

        for target, part in targets:
            suffix = [target] if target else []
            check = ['self-update'] if name == 'self' else [name, 'update', *suffix]
            upgrade = ['self-upgrade'] if name == 'self' else [name, 'upgrade', *suffix]
            entry(f'检查{part}更新', check, 'update')
            if name == 'system':
                entry('预览整机升级', ['system', 'upgrade', '--plan'], 'preview')
            label = '校验并保留授权版本' if name == 'gamepad' else f'升级{part.rstrip()}'
            entry(label + '…', upgrade, 'upgrade')
        if name == 'system':
            entry('预览全量升级', ['system', 'upgrade', 'all', '--plan'], 'preview')
            entry('全量升级…', ['system', 'upgrade', 'all'], 'upgrade')
            entries[-1]['warning'] = ('无需检查报告，将升级整套工作站，包括 AI 助手、Ollama、Emacs、Tailscale 和 Mihomo。'
                                      '下载量较大，网络和远程连接可能中断。')
        items.append(dict(name=name, title=title, group=group, entries=entries))

    component('system', '整机', targets=[('', '整机')],
              warning='请先检查并预览整机更新。仅升级或补装有效报告中的项目，跳过 Ollama、Tailscale、Emacs、手柄和 AI 助手。')
    component('self', 'Workbench 自身', warning='将快进拉取当前分支的上游提交，需要已配置上游且工作区干净。')
    component('menubar', 'WB 菜单栏', warning='升级成功后会重新打开 WB 菜单栏，后台服务继续运行。')
    component('tailscale', 'Tailscale', warning='升级可能暂时中断 VPN 和远程连接。')
    component('mihomo', 'Mihomo', targets=[('subscription', '订阅'), ('core', '内核'), ('ui', '网页界面')],
              warning='更新订阅或内核时代理连接可能短暂中断。')
    component('gamepad', 'Xbox 手柄', warning='保留已授权的手柄程序。未安装时才会安装，不强制重建。')
    component('emacs', 'Emacs', targets=[('runtime', '主程序'), ('packages', '扩展包')])
    component('crossdesk', 'CrossDesk')
    component('ollama', 'Ollama')
    component('ai-agent', '全部 AI 助手', CATEGORIES['ai-agent'], targets=[('', '全部助手')])
    component('platform', '平台依赖', '工作站配置')
    component('profile', '配置与同步', '工作站配置', warning='将快进拉取并部署配置。')
    component('providers', '安装后端', '工作站配置', [('uv', ' uv '), ('pixi', ' Pixi ')])
    included = {item['name'] for item in items}
    titles = {'claude-code': 'Claude Code', 'opencode': 'OpenCode', 'codex': 'Codex',
              'font': '工作站字体', 'texlive': 'MacTeX', 'wezterm': 'WezTerm', 'helix': 'Helix'}
    for name, spec in sorted(specifications(REPO).items()):
        if not NAME.fullmatch(name) or name != spec.get('name'):
            raise ValueError('组件名称无效：' + name)
        if name in included or not all(action in spec['actions'] and supported(spec, action, 'macos')
                and spec['actions'][action].get('arguments', spec.get('arguments')) == ''
                for action in ('update', 'upgrade')):
            continue
        component(name, titles.get(name, name), CATEGORIES[spec['category']])
    return items


def resources(root, directory):
    # Terminal runs the normal unprivileged CLI. Only its existing sudo calls elevate.
    directory.mkdir()
    for name in ('mihomo', 'tailscale'):
        for action in CONTROLS:
            path = directory / (name + '-' + action + '.command')
            path.write_text('#!/bin/sh\nexec ' + shlex.join(command(root, name, action)) + '\n')
            path.chmod(0o755)
    catalog = update_catalog()
    (directory / 'Updates.plist').write_bytes(plistlib.dumps(catalog))
    for item in catalog:
        for entry in item['entries']:
            path = directory / (entry['script'] + '.command')
            argv = entry['args']
            line = shlex.join([*wb(root), *argv])
            if argv == ['menubar', 'upgrade']:
                line += ' && exec ' + shlex.join([*wb(root), 'menubar', 'restart'])
            else:
                line = 'exec ' + line
            path.write_text('#!/bin/sh\n' + line + '\n')
            path.chmod(0o755)


def terminal(root, name, action):
    if action not in CONTROLS:
        return False
    if name == 'tailscale':
        from macos_tailscale_mode import mode
        return mode(root) == 'server'
    return name == 'mihomo'


def run_action(root, name, action):
    args = command(root, name, action)
    if terminal(root, name, action):
        script = application(root).app / 'Contents/Resources' / (name + '-' + action + '.command')
        args = ['/usr/bin/open', '-a', 'Terminal', str(script)]
    return sp.run(args).returncode


def recover_gamepad(root):
    # Do not restart a stopped, healthy or still-unauthorized app. Serialize
    # against explicit wb gamepad stop/restart and recheck under the same lock.
    sys.path.insert(0, str(REPO / 'lib'))
    from workbench.engine import lock, OperationBusy
    import gamepad
    try:
        with lock(root):
            app = gamepad.application(root)
            if state(root, 'gamepad') != '辅助功能已开启，键鼠事件仍被拒绝':
                return
            if 'WBMenuPath' not in plistlib.loads((app.app / 'Contents/Info.plist').read_bytes()):
                return
            app.action('restart')
    except OperationBusy:
        # No restart was attempted. Let the menu retry after installation.
        print('deferred')


def main(root, action, *args):
    app = application(root)
    if action == 'snapshot' and not args:
        print(json.dumps(snapshot(root, MENU_NAMES), ensure_ascii=False))
    elif action == 'center' and not args:
        print(json.dumps(center(root), ensure_ascii=False))
    elif action == 'recover-gamepad' and not args:
        recover_gamepad(root)
    elif action == 'control' and len(args) == 2:
        return run_action(root, *args)
    elif args:
        raise ValueError('无需额外参数')
    elif action in ('install', 'upgrade'):
        info = dict(WBManagementVersion=1, WBRoot=str(root), WBHelper=str(HERE / 'menubar.py'), WBPython=wb(root)[0])
        app.install(revision(), SOURCE, info, resources=lambda path: resources(root, path))
    else:
        app.action(action)
        if action == 'status':
            for name, value in snapshot(root, MENU_NAMES).items():
                print(f'{NAMES[name]} · {value}')
    return 0


if __name__ == '__main__':
    if sys.platform != 'darwin' and sys.argv[1:] == ['list']:
        print('Workbench 菜单栏仅适用于 macOS')
        sys.exit(0)
    if sys.platform != 'darwin' or len(sys.argv) < 2:
        sys.exit('仅支持 macOS，请指定操作')
    try:
        sys.exit(main(Path(os.environ['SOFTWARE_HOME']).resolve(), *sys.argv[1:]))
    except (RuntimeError, OSError, ValueError, sp.CalledProcessError, plistlib.InvalidFileException) as error:
        sys.exit(str(error))
