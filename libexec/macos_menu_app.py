"""User-owned menu apps. Stage, sign and verify before replacing a managed bundle."""
import json
import os
from pathlib import Path
import plistlib
import subprocess as sp
import tempfile
import time


class MenuApp:
    def __init__(self, root, name, bundle, executable, label):
        self.root = root
        self.name = name
        self.bundle = bundle
        self.executable = executable
        self.label = label
        self.current = root / 'apps' / name / 'current'
        self.app = self.current / bundle
        self.binary = self.app / 'Contents/MacOS' / executable
        self.agent = Path.home() / 'Library/LaunchAgents' / (label + '.plist')

    def verify(self, app):
        sp.run(['/usr/bin/codesign', '--verify', '--strict', app], check=True)
        sp.run([app / 'Contents/MacOS' / self.executable, '--check'], check=True)

    def install(self, version, source, info, frameworks=(), resources=None, *, preserve_existing=False):
        self.current.parent.mkdir(parents=True, exist_ok=True)
        if self.current.exists():
            receipt = self.current / 'receipt.json'
            if not receipt.is_file() or self.current.is_symlink() or receipt.is_symlink():
                raise RuntimeError(f'保留未托管的目录：{self.current}')
            record = json.loads(receipt.read_text())
            if record.get('component') != self.name:
                raise RuntimeError(f'安装记录不属于 {self.name}：{receipt}')
            if preserve_existing and self.app.exists():
                # A failed config check must not trigger a rebuild of an app
                # whose ad-hoc signature is already trusted by macOS.
                self.verify(self.app)
                print('已保留手柄应用和原签名。')
                if record.get('version') != version:
                    print('如需替换原生应用，请显式运行 wb gamepad upgrade --rebuild，可能需要重新授权。')
                return
            if record.get('version') == version:
                try:
                    self.verify(self.app)
                    print('已安装当前版本')
                    return
                except (OSError, sp.CalledProcessError):
                    pass
        with tempfile.TemporaryDirectory(dir=self.current.parent) as temporary:
            stage = Path(temporary) / 'staged'
            app = stage / self.bundle
            binary = app / 'Contents/MacOS' / self.executable
            binary.parent.mkdir(parents=True)
            metadata = dict(CFBundleIdentifier=self.label, CFBundleName=app.stem,
                            CFBundleExecutable=self.executable, CFBundlePackageType='APPL',
                            CFBundleVersion='1', CFBundleShortVersionString='1.0',
                            LSMinimumSystemVersion='12.0', LSUIElement=True, **info)
            (app / 'Contents/Info.plist').write_bytes(plistlib.dumps(metadata))
            if resources:
                resources(app / 'Contents/Resources')
            flags = [part for framework in ('Cocoa', *frameworks) for part in ('-framework', framework)]
            sp.run(['/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-O2',
                    '-mmacosx-version-min=12.0', *flags, source, '-o', binary], check=True)
            sp.run(['/usr/bin/codesign', '--sign', '-', '--force', app], check=True)
            self.verify(app)
            record = dict(component=self.name, version=version, provider='native')
            (stage / 'receipt.json').write_text(json.dumps(record) + '\n')
            old = Path(temporary) / 'previous'
            if self.current.exists():
                self.current.rename(old)
            try:
                stage.rename(self.current)
            except OSError:
                if old.exists():
                    old.rename(self.current)
                raise
        print(f'已安装 {self.app}，运行 workbench {self.name} start 打开。已运行的实例需重新打开。')

    def login_spec(self):
        return dict(Label=self.label, ProgramArguments=['/usr/bin/open', '-g', str(self.app)], RunAtLoad=True)

    def login_status(self):
        path = self.agent
        if path.is_symlink() or (path.exists() and plistlib.loads(path.read_bytes()) != self.login_spec()):
            return 'external'
        return 'enabled' if path.exists() else 'disabled'

    def login(self, action):
        path = self.agent
        if self.login_status() == 'external':
            if action in ('list', 'status'):
                print('登录启动设置由其他安装管理')
                return
            raise RuntimeError(f'保留其他安装或自定义登录设置：{path}')
        if action == 'enable':
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                with path.open('xb') as stream:
                    plistlib.dump(self.login_spec(), stream)
        elif action == 'disable':
            path.unlink(missing_ok=True)
        print('下次登录自动启动：' + ('是' if path.exists() else '否'))

    def action(self, action):
        if action in ('list', 'status', 'enable', 'disable'):
            if action == 'enable':
                self.verify(self.app)
            print('应用：', self.app if self.binary.is_file() else '未安装')
            self.login(action)
            if action != 'status':
                return
        if not self.binary.is_file():
            raise RuntimeError(f'请先运行 workbench {self.name} install')
        if action in ('check', 'start', 'restart', 'open'):
            self.verify(self.app)
        if action == 'status':
            sp.run([self.binary, '--status'], check=True)
        elif action in ('stop', 'restart'):
            sp.run([self.binary, '--stop'], check=True)
            if action == 'restart':
                deadline = time.monotonic() + 5
                while sp.run([self.binary, '--running']).returncode == 0:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('应用尚未退出')
                    time.sleep(0.1)
        elif action not in ('check', 'start', 'open'):
            raise RuntimeError('不支持的操作：' + action)
        if action in ('start', 'restart', 'open'):
            sp.run(['/usr/bin/open', *([] if action == 'open' else ['-g']), self.app], check=True)
