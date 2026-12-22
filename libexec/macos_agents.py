"""Login policy for Workbench's user daemons, independent of the current session."""
from pathlib import Path
import plistlib
import tempfile

LABELS = {'emacs': 'org.gnu.emacs.daemon', 'ollama': 'io.workbench.ollama'}


def agent_path(name):
    return Path.home() / 'Library/LaunchAgents' / (LABELS[name] + '.plist')


def definition(root, name, enabled=True):
    spec = dict(Label=LABELS[name], RunAtLoad=enabled, KeepAlive=enabled)
    if name == 'emacs':
        spec.update(ProgramArguments=[str(root / 'bin/emacs-daemon')],
                    EnvironmentVariables={'SOFTWARE_HOME': str(root)},
                    ProcessType='Interactive', LimitLoadToSessionType='Aqua', ThrottleInterval=10)
    else:
        spec.update(ProgramArguments=[str(root / 'bin/ollama'), 'serve'],
                    StandardOutPath=str(root / 'logs/ollama.log'),
                    StandardErrorPath=str(root / 'logs/ollama.log'))
    return spec


def login(root, name, path=None):
    path = path or agent_path(name)
    if path.is_symlink():
        return 'external'
    if not path.exists():
        return 'missing'
    try:
        current = plistlib.loads(path.read_bytes())
    except (plistlib.InvalidFileException, ValueError):
        return 'external'
    for enabled in (True, False):
        if current == definition(root, name, enabled):
            return 'enabled' if enabled else 'disabled'
    return 'external'


def deployment(root, name, path):
    # Re-applying the service or manually starting it must preserve opt-out.
    current = login(root, name, path)
    if current == 'external':
        raise RuntimeError(f'保留其他安装或自定义登录设置：{path}')
    return definition(root, name, current != 'disabled')


def set_login(root, name, enabled):
    path = agent_path(name)
    current = login(root, name, path)
    if current == 'missing':
        raise RuntimeError(f'请先运行 wb {name} apply service' if name == 'emacs' else '请先运行 wb ollama apply')
    if current == 'external':
        raise RuntimeError(f'保留其他安装或自定义登录设置：{path}')
    if enabled != (current == 'enabled'):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                plistlib.dump(definition(root, name, enabled), stream)
                stream.flush()
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
    print('下次登录自动启动：' + ('是' if enabled else '否'))
