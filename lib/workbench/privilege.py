"""Keep the terminal's sudo ticket alive for one installation workflow."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import threading

from .ui import Console


def needs_admin(steps, platform=None):
    for step in steps:
        name, action = step['component'], step['action']
        if platform == 'steamdeck':
            # Deck builds and Mihomo service control are user-owned. Only
            # system Tailscale operations and network setup need root.
            if name == 'tailscale' and action in ('upgrade', 'apply', 'start', 'stop', 'restart', 'set'):
                return True
            if name == 'mihomo' and (action == 'apply' or action == 'upgrade'
                    and step.get('command', [])[-2:] == ['upgrade', 'core']):
                return True
            continue
        if platform == 'macos' and name == 'emacs' and step.get('command', [])[-1:] in (['packages'], ['service']):
            continue
        if (name in ('platform', 'emacs', 'texlive', 'crossdesk') and action in ('install', 'upgrade', 'offer')
                or name == 'tailscale' and action in ('install', 'upgrade', 'apply', 'start', 'stop', 'restart', 'set')
                or name == 'mihomo' and action in ('apply', 'start', 'stop', 'restart')):
            return True
        if name == 'mihomo' and action == 'upgrade' and step.get('command', [])[-2:] == ['upgrade', 'core']:
            return True
    return False


@contextmanager
def sudo_session(steps, platform, root=None):
    if platform == 'macos' and any(step['component'] == 'tailscale' for step in steps):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'libexec'))
        import macos_tailscale_mode as variants
        root = root if root is not None else Path(os.environ.get('SOFTWARE_HOME', Path.home() / 'Software'))
        if variants.mode(root) == 'personal':
            # The app's LocalAPI runs as the logged-in user. Only installation
            # (including apply on a fresh machine) needs an administrator ticket.
            steps = [step for step in steps if step['component'] != 'tailscale'
                     or step['action'] in ('install', 'upgrade', 'apply')]
    if platform not in ('macos', 'steamdeck') or not needs_admin(steps, platform):
        yield
        return
    # Remote Deck operations retain the network backend's SSH protection;
    # deferred workflow steps have already been removed by the executor.
    if platform == 'steamdeck' and os.environ.get('SSH_CONNECTION'):
        yield
        return
    interactive = sys.stdin.isatty()
    if platform == 'macos' and not interactive:
        yield
        return
    if not any(step['action'] == 'upgrade' for step in steps) or os.environ.get('WB_VERBOSE') == '1':
        Console().print('管理员验证：在开始执行前验证 sudo 授权；如有密码提示请在当前终端输入，已有有效授权可能无需再次输入。本次任务期间自动维持授权。')
    # sudo reads the password from the terminal. Never pipe, capture or store it.
    if subprocess.run(['/usr/bin/sudo', *([] if interactive else ['-n']), '-v']).returncode:
        raise RuntimeError('管理员验证失败，安装尚未开始。请在 Deck 本机终端运行该命令以输入密码。'
                           if platform == 'steamdeck' else '管理员验证失败，安装尚未开始。')
    stop = threading.Event()

    def renew():
        while not stop.wait(45):
            try:
                result = subprocess.run(['/usr/bin/sudo', '-n', '-v'],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                if result.returncode:
                    return
            except (OSError, subprocess.TimeoutExpired):
                return

    worker = threading.Thread(target=renew, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=11)

