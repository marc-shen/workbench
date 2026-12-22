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
