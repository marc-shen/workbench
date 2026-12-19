#!/usr/bin/env python3
"""User-owned Ollama releases and launchd/systemd services."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess as sp
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

import mac_runtime
import linux_runtime as linux
from software import atomic_link, fetch, receipt, run

UPSTREAM = 'https://github.com/ollama/ollama'
LABEL = 'io.workbench.ollama'
UNIT = 'workbench-ollama.service'
HOST = '127.0.0.1:11434'
MODEL = 'qwen3-embedding:0.6b'


def latest(root):
    path = root / 'downloads/ollama/latest.json'
    try:
        fetch('https://api.github.com/repos/ollama/ollama/releases/latest', path)
        release = json.loads(path.read_text())
    except (OSError, sp.SubprocessError):
        if not shutil.which('gh'):
            raise
        from download_network import environment as download_environment
        result = sp.run(['gh', 'api', 'repos/ollama/ollama/releases/latest'],
                        capture_output=True, text=True, timeout=45, env=download_environment(root))
        if result.returncode:
            raise RuntimeError('无法查询 Ollama 版本：' + result.stderr.strip())
        release = json.loads(result.stdout)
    if release.get('draft') or release.get('prerelease'):
        raise RuntimeError('Ollama 返回了非正式版')
    return release


def select_asset(release, host, machine):
    arch = {'x86_64': 'amd64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(machine)
    if not arch:
        raise RuntimeError('Ollama 不支持此架构：' + machine)
    tag = release['tag_name']
    if not re.fullmatch(r'v?\d[\w.+-]*', tag):
        raise RuntimeError('无效 Ollama 版本号')
    name = 'ollama-darwin.tgz' if host == 'macos' else f'ollama-linux-{arch}.tar.zst'
    matches = [a for a in release['assets'] if a['name'] == name]
    if len(matches) != 1:
        raise RuntimeError('官方版本缺少安装包：' + name)
    asset = matches[0]
    if not re.fullmatch(r'sha256:[0-9a-fA-F]{64}', asset.get('digest') or ''):
        raise RuntimeError('官方安装包缺少 SHA256')
    if asset['browser_download_url'] != f'{UPSTREAM}/releases/download/{tag}/{name}':
        raise RuntimeError('安装包不是 Ollama 官方 GitHub 地址')
    return asset, asset['digest'].split(':')[1].lower()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def extract(package, destination, root):
    if package.name.endswith('.zst'):
        # Pixi supplies zstd without altering SteamOS or requiring root.
        with sp.Popen([str(root / 'bin/pixi'), 'exec', '--spec', 'zstd', '--',
                       'zstd', '-dc', str(package)], stdout=sp.PIPE) as process:
            try:
                with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
                    archive.extractall(destination, filter='data')
            except BaseException:
                process.kill()
                raise
            finally:
                process.stdout.close()
            if process.wait():
                raise RuntimeError('Ollama zstd 解压失败')
    else:
        with tarfile.open(package) as archive:
            archive.extractall(destination, filter='data')


def binary(root):
    return root / 'bin/ollama'


def verify(path):
    result = sp.run([str(path), '--version'], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Ollama CLI 检查失败：' + result.stderr.strip())
    return (result.stdout + result.stderr).strip()


def environment(root):
    return {'OLLAMA_HOST': HOST, 'OLLAMA_MODELS': str(root / 'data/ollama/models'),
            'OLLAMA_NO_CLOUD': '1'}


def write_launcher(path, executable, root):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\nset -e\n' + ''.join(
        f'export {key}={shlex.quote(value)}\n' for key, value in environment(root).items()) +
        'exec ' + shlex.quote(str(executable)) + ' "$@"\n')
    path.chmod(0o755)


def install(root, host, update=False):
    current = root / 'apps/ollama/current'
    if not update and (current / 'receipt.json').is_file():
        verify(current / 'launch/ollama')
        atomic_link(current / 'launch/ollama', binary(root), root)
        print('[SKIP] Ollama 已安装')
        return
    if host == 'macos' and int(platform.mac_ver()[0].split('.')[0]) < 14:
        raise RuntimeError('Ollama 要求 macOS 14 或更新版本')
    print('[OLLAMA 1/3] 查询官方最新正式版', flush=True)
    release = latest(root)
    asset, expected = select_asset(release, host, platform.machine())
    package = root / 'downloads/ollama' / release['tag_name'] / asset['name']
    if not package.is_file() or digest(package) != expected:
        size = f'（{asset["size"] / 1024**3:.2f} GiB）' if asset.get('size') else ''
        print(f'[OLLAMA 2/3] 下载 {release["tag_name"]} / {asset["name"]}{size}', flush=True)
        fetch(asset['browser_download_url'], package)
    else:
        print('[OLLAMA 2/3] 复用已校验的安装包', flush=True)
    if digest(package) != expected:
        package.unlink()
        raise RuntimeError('Ollama SHA256 校验失败')
    parent = root / 'apps/ollama'
    parent.mkdir(parents=True, exist_ok=True)
    app = parent / (release['tag_name'] + '-' + expected[:12])
    if not (app / 'receipt.json').is_file():
        print('[OLLAMA 3/3] SHA256 校验通过；解压并验证程序', flush=True)
        with tempfile.TemporaryDirectory(prefix='.install-', dir=parent) as temporary:
            stage = Path(temporary)
            extract(package, stage, root)
            executable = stage / ('ollama' if host == 'macos' else 'bin/ollama')
            verify(executable)
            # Resolve the final location before publishing the immutable release.
            write_launcher(stage / 'launch/ollama', app / executable.relative_to(stage), root)
            receipt(stage, dict(name='ollama', version=release['tag_name'], backend='upstream',
                                url=asset['browser_download_url'], sha256=expected))
            stage.rename(app)
    else:
        print('[OLLAMA 3/3] 检查已有版本', flush=True)
    verify(app / 'launch/ollama')
    atomic_link(app, current, root)
    atomic_link(current / 'launch/ollama', binary(root), root)
    print('Ollama 已安装')


def service_path(host):
    if host == 'macos':
        return Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
    return Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'systemd/user' / UNIT


def systemd_quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '$$') + '"'


def apply(root, host):
    verify(binary(root))
    (root / 'data/ollama/models').mkdir(parents=True, exist_ok=True)
    (root / 'logs').mkdir(parents=True, exist_ok=True)
    path = service_path(host)
    path.parent.mkdir(parents=True, exist_ok=True)
    if host == 'macos':
        path.write_bytes(plistlib.dumps(dict(Label=LABEL,
            ProgramArguments=[str(binary(root)), 'serve'], RunAtLoad=True, KeepAlive=True,
            StandardOutPath=str(root / 'logs/ollama.log'),
            StandardErrorPath=str(root / 'logs/ollama.log'))))
    else:
        path.write_text('[Unit]\nDescription=Workbench Ollama\nAfter=network.target\n\n'
                        '[Service]\nExecStart=' + systemd_quote(binary(root)) + ' serve\n'
                        'Restart=on-failure\nRestartSec=3\n\n[Install]\nWantedBy=default.target\n')
        run(['systemctl', '--user', 'daemon-reload'])


def api(path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f'http://{HOST}/api/{path}', timeout=2) as response:
            data = json.load(response)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError, urllib.error.URLError):
        return {}


def api_ready():
    return isinstance(api('tags').get('models'), list)


def runtime_status(root, host, upgrade=False):
    mac = host == 'macos'
    program = binary(root)
    fragment = service_path(host)
    current = root / 'apps/ollama/current'
    installed = json.loads((current / 'receipt.json').read_text())['version'].removeprefix('v')
    try:
        pid = mac_runtime.job_pid(LABEL, program) if mac else linux.service_pid(UNIT, fragment)
        if not pid:
            print(f'Ollama 已安装 {installed}，Workbench 服务未运行')
            return 0
        relative = Path('ollama' if mac else 'bin/ollama')
        executable = (current / relative).resolve(strict=True)
        if mac:
            mapped = mac_runtime.mapped_binary(pid)
            expected = (executable, executable.stat().st_ino)
            path, matches = mapped[0], mapped == expected
        else:
            path = linux.executable(pid)
        if not path.is_relative_to(current.parent) or path.relative_to(current.parent).parts[1:] != relative.parts:
            raise linux.Pending('服务进程不属于当前 Workbench 安装')
        if not mac:
            matches = linux.matches(pid, executable)
        live = api('version').get('version')
        print(f'Ollama 已安装 {installed}，服务 {live or "未就绪"}（PID {pid}）')
        if matches and live == installed:
            return 0
        if not upgrade:
            raise linux.Pending('服务未匹配安装版本')
        if not live or api('ps').get('models') != []:
            raise linux.Pending('无法确认服务空闲')
        idle = (mac_runtime.idle_sockets(pid, listener=HOST) if mac else
                linux.idle_sockets(pid, listener=int(HOST.split(':')[1])))
        if not idle:
            raise linux.Pending('存在连接或无法确认监听端口')

        def ready(new):
            return api('version').get('version') == installed and (
                mac_runtime.mapped_binary(new) == expected if mac else linux.matches(new, executable))

        if mac:
            mac_runtime.restart(LABEL, program, pid, ready)
        else:
            linux.restart_service(UNIT, fragment, pid, ready)
        return 0
    except (linux.Pending, PermissionError, ProcessLookupError) as error:
        print(f'[PENDING] Ollama {error}，请检查 wb ollama status，空闲时运行 wb ollama restart')
        return 2


def service(root, host, action):
    domain = f'gui/{os.getuid()}'
    target = domain + '/' + LABEL
    if action == 'status':
        return sp.call(['launchctl', 'print', target] if host == 'macos' else
                       ['systemctl', '--user', 'status', UNIT, '--no-pager'])
    if action == 'logs':
        return sp.call(['tail', '-n', '100', str(root / 'logs/ollama.log')] if host == 'macos' else
                       ['journalctl', '--user', '-u', UNIT, '-n', '100', '--no-pager'])
    if action in ('stop', 'restart'):
        if host == 'macos':
            loaded = sp.run(['launchctl', 'print', target], capture_output=True).returncode == 0
            if loaded:
                run(['launchctl', 'bootout', target])
        else:
            run(['systemctl', '--user', 'stop', UNIT])
        if action == 'stop':
            return 0
    if action == 'start':
        command = ['launchctl', 'print', target] if host == 'macos' else ['systemctl', '--user', 'is-active', '--quiet', UNIT]
        if sp.run(command, capture_output=True).returncode == 0 and api_ready():
            print('Ollama 服务已就绪')
            return 0
    if api_ready():
        raise RuntimeError('11434 上已有其他 Ollama 服务；可直接 wb ollama pull，或停止已有服务后重试')
    apply(root, host)
    if host == 'macos':
        # Remove a loaded but unhealthy job before bootstrapping its new definition.
        if sp.run(['launchctl', 'print', target], capture_output=True).returncode == 0:
            run(['launchctl', 'bootout', target])
        run(['launchctl', 'bootstrap', domain, service_path(host)])
    else:
        run(['systemctl', '--user', 'enable', UNIT])
        run(['systemctl', '--user', 'restart', UNIT])
    for _ in range(30):
        if api_ready():
            print('Ollama API 就绪：http://' + HOST)
            return 0
        time.sleep(1)
    raise RuntimeError('Ollama 启动未就绪；运行 wb ollama logs 查看原因')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['install', 'upgrade', 'list', 'check', 'apply',
                                         'start', 'stop', 'restart', 'status', 'logs', 'pull'])
    parser.add_argument('model', nargs='?')
    args = parser.parse_args()
    if args.model and args.action != 'pull':
        parser.error('只有 pull 接受模型名称')
    root = Path(os.environ.get('SOFTWARE_HOME', str(Path.home() / 'Software'))).resolve()
    host = os.environ.get('PROFILE_PLATFORM', 'macos' if platform.system() == 'Darwin' else 'linux')
    if args.action in ('install', 'upgrade'):
        install(root, host, args.action == 'upgrade')
        if args.action == 'upgrade':
            return runtime_status(root, host, upgrade=True)
    elif args.action in ('list', 'check'):
        if not binary(root).is_file():
            print('Ollama 未安装；运行 wb ollama install')
            return 1 if args.action == 'check' else 0
        cli = verify(binary(root))
        if args.action == 'check':
            return runtime_status(root, host)
        print(str(binary(root)) + '\n' + cli)
    elif args.action == 'apply':
        apply(root, host)
    elif args.action == 'pull':
        model = args.model or MODEL
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]*', model):
            parser.error('无效模型名称')
        if not api_ready():
            raise RuntimeError('请先运行 wb ollama start')
        run([binary(root), 'pull', model])
    else:
        result = service(root, host, args.action)
        if not result and args.action == 'restart':
            return runtime_status(root, host)
        return result
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, sp.SubprocessError) as error:
        raise SystemExit(str(error))
