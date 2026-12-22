"""Build an isolated menu bar app from the checkout. No Python GUI dependencies."""
import hashlib
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from macos_menu_app import MenuApp

SOURCE = Path(__file__).resolve().parents[1] / 'components/gamepad'
BUNDLE = 'Workbench Gamepad.app'
LABEL = 'org.workbench.gamepad'


def revision():
    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update(Path(__file__).with_name('macos_menu_app.py').read_bytes())
    for name in ('Gamepad.m', 'Mapping.m', 'mapping.json'):
        digest.update((SOURCE / name).read_bytes())
    return digest.hexdigest()[:12]


def application(root):
    return MenuApp(root, 'gamepad', BUNDLE, 'Gamepad', LABEL)


def login(root, action):
    application(root).login(action)


def main(root, action):
    app = application(root)
    config = root / 'config/gamepad/mapping.json'
    if action in ('install', 'upgrade'):
        config.parent.mkdir(parents=True, exist_ok=True)
        if not config.exists():
            with config.open('xb') as stream:
                stream.write((SOURCE / 'mapping.json').read_bytes())
        app.install(revision(), SOURCE / 'Gamepad.m',
                    dict(WBMappingPath=str(config), WBMenuPath=str(root / 'apps/menubar/current/Workbench.app')),
                    ('GameController', 'CoreGraphics', 'ApplicationServices'))
        return
    if action in ('list', 'status'):
        print('映射：', config)
    if action == 'restart' and app.binary.exists():
        info = plistlib.loads((app.app / 'Contents/Info.plist').read_bytes())
        if 'WBMenuPath' not in info:
            # Legacy builds don't recognize --running and would start an extra GUI.
            app.action('stop')
            import time
            time.sleep(1)
            action = 'start'
    app.action(action)


if __name__ == '__main__':
    if sys.platform != 'darwin' and sys.argv[1:] == ['list']:
        print('Xbox 手柄遥控仅适用于 macOS')
        sys.exit(0)
    if sys.platform != 'darwin' or len(sys.argv) != 2:
        sys.exit('仅支持 macOS，无需额外参数')
    try:
        main(Path(os.environ['SOFTWARE_HOME']).resolve(), sys.argv[1])
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError, plistlib.InvalidFileException) as error:
        sys.exit(str(error))
