"""A read-only status snapshot and a small allowlist of existing Workbench actions."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shlex
import subprocess as sp
import sys

from macos_menu_app import MenuApp

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SOURCE = REPO / 'commands/menubar/Workbench.m'
BUNDLE = 'Workbench.app'
LABEL = 'org.workbench.menubar'
NAMES = dict(tailscale='Tailscale', mihomo='Mihomo', gamepad='Xbox 手柄', emacs='Emacs', ollama='Ollama')
CONTROLS = ('start', 'stop', 'restart')


def revision():
    digest = hashlib.sha256()
    for path in (Path(__file__), HERE / 'macos_menu_app.py', SOURCE):
        digest.update(path.read_bytes())
    digest.update(str(REPO).encode())
    return digest.hexdigest()[:12]


def application(root):
    return MenuApp(root, 'menubar', BUNDLE, 'Workbench', LABEL)


def wb(root):
    python = root / 'bin/python3'
    return [str(python) if python.is_file() else sys.executable, '-B', str(REPO / 'bin/workbench'),
            '--prefix', str(root)]


def command(root, name, action):
    if name not in NAMES or action not in (*CONTROLS, 'open'):
        raise ValueError('不支持的菜单操作')
    if action == 'open':
        if name == 'emacs':
            return ['/usr/bin/open', str(Path.home() / 'Applications/Emacs Client.app')]
        if name == 'ollama':
            return ['/usr/bin/open', 'http://127.0.0.1:11434/']
    return [*wb(root), name, action]


def resources(root, directory):
    # Terminal runs the normal unprivileged CLI. Only its existing sudo calls elevate.
    directory.mkdir()
    for name in ('mihomo', 'tailscale'):
        for action in CONTROLS:
            path = directory / (name + '-' + action + '.command')
            path.write_text('#!/bin/sh\nexec ' + shlex.join(command(root, name, action)) + '\n')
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


def probe(args):
    return sp.run(args, text=True, capture_output=True, timeout=4)


def job(label):
    result = probe(['/bin/launchctl', 'print', label])
    if result.returncode:
        return '已停止' if 'Could not find service' in result.stderr else '状态未知'
    return '运行中' if any(line.strip() == 'state = running' for line in result.stdout.splitlines()) else '已停止'


def state(root, name):
    if name == 'tailscale':
        import macos_tailscale_mode as tailscale
        mode = tailscale.existing(root)
        if not mode or not tailscale.binary(root).is_file():
            return '未安装'
        if mode == 'server' and not tailscale.server.loaded():
            return '已停止'
        result = probe([*tailscale.command(root), 'status', '--json'])
        value = json.loads(result.stdout).get('BackendState')
        return {'Running': '已连接', 'Stopped': '已断开', 'NeedsLogin': '待登录',
                'NeedsMachineAuth': '待批准', 'Starting': '连接中'}.get(value, '状态未知')
    if name == 'mihomo':
        if not Path('/Library/LaunchDaemons/io.workbench.mihomo.plist').is_file():
            return '未安装'
        state = job('system/io.workbench.mihomo')
        if state != '运行中':
            return state
        # A loaded job alone does not guarantee a responding dashboard.
        import http.client
        client = http.client.HTTPConnection('127.0.0.1', 9090, timeout=2)
        try:
            client.request('GET', '/configs')
            cfg = json.load(client.getresponse())
            mode = {'rule': '规则', 'global': '全局', 'direct': '直连'}.get(cfg['mode'], '运行中')
            return mode + (' · TUN 开' if cfg['tun']['enable'] else ' · TUN 关')
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return '控制器无响应'
        finally:
            client.close()
    if name == 'gamepad':
        import gamepad
        app = gamepad.application(root)
        if not app.binary.is_file():
            return '未安装'
        result = probe([app.binary, '--status'])
        for line in result.stdout.splitlines():
            if line.startswith('菜单栏应用：'):
                return line.split('：', 1)[1].removeprefix('运行中 · ')
        return '状态未知'
    label = {'emacs': 'org.gnu.emacs.daemon', 'ollama': 'io.workbench.ollama'}[name]
    if not (Path.home() / 'Library/LaunchAgents' / (label + '.plist')).is_file():
        return '未配置'
    return job(f'gui/{os.getuid()}/{label}')


def snapshot(root):
    def inspect(name):
        try:
            return state(root, name)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, sp.SubprocessError):
            return '状态未知'
    with ThreadPoolExecutor(max_workers=len(NAMES)) as pool:
        return dict(zip(NAMES, pool.map(inspect, NAMES)))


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
        print(json.dumps(snapshot(root), ensure_ascii=False))
    elif action == 'recover-gamepad' and not args:
        recover_gamepad(root)
    elif action == 'control' and len(args) == 2:
        return run_action(root, *args)
    elif args:
        raise ValueError('无需额外参数')
    elif action in ('install', 'upgrade'):
        info = dict(WBRoot=str(root), WBHelper=str(HERE / 'menubar.py'), WBPython=wb(root)[0])
        app.install(revision(), SOURCE, info, resources=lambda path: resources(root, path))
    else:
        app.action(action)
        if action == 'status':
            for name, value in snapshot(root).items():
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
