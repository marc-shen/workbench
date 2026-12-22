"""Build an isolated menu bar app from the checkout. No Python GUI dependencies."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / 'components/gamepad'
BUNDLE = 'Workbench Gamepad.app'
LABEL = 'org.workbench.gamepad'


def revision():
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for name in ('Gamepad.m', 'Mapping.m', 'mapping.json'):
        digest.update((SOURCE / name).read_bytes())
    return digest.hexdigest()[:12]


def verify(app):
    subprocess.run(['/usr/bin/codesign', '--verify', '--strict', app], check=True)
    subprocess.run([app / 'Contents/MacOS/Gamepad', '--check'], check=True)


def install(root):
    folder = root / 'apps/gamepad'
    folder.mkdir(parents=True, exist_ok=True)
    current = folder / 'current'
    config = root / 'config/gamepad/mapping.json'
    config.parent.mkdir(parents=True, exist_ok=True)
    if not config.exists():
        with config.open('xb') as stream:
            stream.write((SOURCE / 'mapping.json').read_bytes())
    version = revision()
    if current.exists():
        receipt = current / 'receipt.json'
        if not receipt.is_file() or current.is_symlink() or receipt.is_symlink():
            raise RuntimeError(f'保留未托管的目录：{current}')
        record = json.loads(receipt.read_text())
        if record.get('component') != 'gamepad':
            raise RuntimeError(f'安装记录不属于 gamepad：{receipt}')
        if record.get('version') == version:
            try:
                verify(current / BUNDLE)
                print('已安装当前版本')
                return
            except (OSError, subprocess.CalledProcessError):
                pass
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        stage = Path(temporary) / 'staged'
        app = stage / BUNDLE
        binary = app / 'Contents/MacOS/Gamepad'
        binary.parent.mkdir(parents=True)
        info = dict(CFBundleIdentifier=LABEL, CFBundleName='Workbench Gamepad',
                    CFBundleExecutable='Gamepad', CFBundlePackageType='APPL',
                    CFBundleVersion='1', CFBundleShortVersionString='1.0',
                    LSMinimumSystemVersion='12.0', LSUIElement=True,
                    WBMappingPath=str(config))
        (app / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        subprocess.run(['/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-O2',
                        '-mmacosx-version-min=12.0', '-framework', 'Cocoa',
                        '-framework', 'GameController', '-framework', 'CoreGraphics',
                        '-framework', 'ApplicationServices',
                        SOURCE / 'Gamepad.m', '-o', binary], check=True)
        subprocess.run(['/usr/bin/codesign', '--sign', '-', '--force', app], check=True)
        verify(app)
        record = dict(component='gamepad', version=version, provider='native')
        (stage / 'receipt.json').write_text(json.dumps(record) + '\n')
        old = Path(temporary) / 'previous'
        if current.exists():
            current.rename(old)
        try:
            stage.rename(current)
        except OSError:
            if old.exists():
                old.rename(current)
            raise
    print(f'已安装 {current / BUNDLE}，运行 workbench gamepad start 打开。已运行的实例需退出后重新打开。')


def login(root, action):
    path = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
    spec = dict(Label=LABEL, ProgramArguments=['/usr/bin/open', '-g', str(root / 'apps/gamepad/current' / BUNDLE)],
                RunAtLoad=True)
    if path.is_symlink() or (path.exists() and plistlib.loads(path.read_bytes()) != spec):
        if action in ('list', 'status'):
            print('登录启动设置由其他安装管理')
            return
        raise RuntimeError(f'保留其他安装或自定义登录设置：{path}')
    if action == 'enable':
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open('xb') as stream:
                plistlib.dump(spec, stream)
    elif action == 'disable':
        path.unlink(missing_ok=True)
    print('下次登录自动启动：' + ('是' if path.exists() else '否'))


def main(root, action):
    app = root / 'apps/gamepad/current' / BUNDLE
    binary = app / 'Contents/MacOS/Gamepad'
    if action in ('install', 'upgrade'):
        install(root)
        return
    if action in ('list', 'status', 'enable', 'disable'):
        if action == 'enable':
            verify(app)
        print('应用：', app if binary.is_file() else '未安装')
        print('映射：', root / 'config/gamepad/mapping.json')
        login(root, action)
        if action != 'status':
            return
    if not binary.is_file():
        raise RuntimeError('请先运行 workbench gamepad install')
    if action in ('status', 'stop'):
        subprocess.run([binary, '--' + action], check=True)
    elif action in ('check', 'start'):
        verify(app)
        if action == 'start':
            subprocess.run(['/usr/bin/open', '-g', app], check=True)
            print('在菜单栏手柄图标中查看连接状态、授权或暂停。')
    else:
        raise RuntimeError('不支持的操作：' + action)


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
