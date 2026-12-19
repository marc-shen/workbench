"""Read current-user Linux process state without requiring root, ps or lsof."""
import os
from pathlib import Path
import re
import select
import signal
import subprocess as sp
import sys
import time

PROC = Path('/proc')


class Pending(RuntimeError):
    """The upgrade is installed but replacing a running process is unsafe."""


def executable(pid):
    process = PROC / str(pid)
    if process.stat().st_uid != os.getuid():
        raise Pending('进程不属于当前用户')
    return Path(os.readlink(process / 'exe').removesuffix(' (deleted)'))


def matches(pid, binary):
    # dpkg can replace a binary in place, leaving the old inode mapped.
    return (PROC / str(pid) / 'exe').samefile(binary)


def processes(name):
    for process in PROC.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if process.stat().st_uid != os.getuid():
                continue
            path = executable(int(process.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            if (process / 'comm').read_text().strip() == name:
                raise Pending(f'无法核实 {name} 进程归属')
            continue
        if path.name == name:
            yield int(process.name), path


def socket_ids(process):
    result = set()
    for fd in (process / 'fd').iterdir():
        try:
            name = os.readlink(fd)
        except FileNotFoundError:
            continue
        if name.startswith('socket:['):
            result.add(name[8:-1])
    return result


def idle_sockets(pid, *, signaling_port=None, listener=None):
    """Match only this process's sockets in its network namespace."""
    process = PROC / str(pid)
    sockets = socket_ids(process)
    seen = False
    for protocol in ('tcp', 'tcp6', 'udp', 'udp6'):
        table = process / 'net' / protocol
        if protocol.endswith('6') and not table.exists():
            continue
        for line in table.read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) < 10:
                return False
            if fields[9] not in sockets:
                continue
            seen = True
            if protocol.startswith('udp'):
                return False
            if fields[3] == '0A':  # TCP_LISTEN
                # A client waiting for accept() has no process fd of its own.
                if fields[4].split(':')[-1].strip('0'):
                    return False
                if listener and fields[1] == f'0100007F:{listener:04X}':
                    listener = None
                continue
            if not signaling_port or fields[3] != '01' or not fields[2].endswith(f':{signaling_port:04X}'):
                return False
            signaling_port = None
    return seen and listener is None and sockets == socket_ids(process)


def desktop_session(pid):
    """Use the app's display, never the SSH client's display or arbitrary environment."""
    process = PROC / str(pid)
    keys = {'DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'XDG_CURRENT_DESKTOP',
            'XDG_RUNTIME_DIR', 'XDG_SESSION_TYPE', 'XDG_SESSION_ID', 'LANG',
            'GAMESCOPE_WAYLAND_DISPLAY', 'WINIT_X11_SCALE_FACTOR', 'CROSSDESK_DECK_INPUT',
            'SteamAppId', 'SteamGameId'}
    env = {'HOME': str(Path.home()), 'PATH': '/usr/local/bin:/usr/bin:/bin'}
    for entry in (process / 'environ').read_bytes().split(b'\0'):
        key, _, value = entry.partition(b'=')
        if value and os.fsdecode(key) in keys:
            env[os.fsdecode(key)] = os.fsdecode(value)
    runtime = Path(f'/run/user/{os.getuid()}')
    if env.get('XDG_RUNTIME_DIR', str(runtime)) != str(runtime):
        raise Pending('无法核实原图形会话的用户目录')
    env['XDG_RUNTIME_DIR'] = str(runtime)
    env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={runtime}/bus'
    if 'DISPLAY' in env and not re.fullmatch(r':\d+(?:\.\d+)?', env['DISPLAY']):
        raise Pending('原显示地址不是本地 X11 显示器')
    if 'WAYLAND_DISPLAY' in env:
        display = Path(env['WAYLAND_DISPLAY'])
        if (runtime / display).parent != runtime or display.name in ('', '.', '..'):
            raise Pending('无法核实原 Wayland 显示地址')
    if not ('DISPLAY' in env or 'WAYLAND_DISPLAY' in env):
        raise Pending('无法识别 CrossDesk 原图形会话')
    # Steam's container-only paths may not exist in the host namespace.
    if env.get('XAUTHORITY') == '/run/pressure-vessel/Xauthority' and not Path(env['XAUTHORITY']).exists():
        del env['XAUTHORITY']
    if env.get('GAMESCOPE_WAYLAND_DISPLAY', '').startswith('/run/pressure-vessel/'):
        del env['GAMESCOPE_WAYLAND_DISPLAY']
    args = (process / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')[1:]
    if args not in ([], [b'--autostart']):
        raise Pending('CrossDesk 使用了自定义启动参数')
    return env, [os.fsdecode(arg) for arg in args]


# Open and authenticate to the display before asking the old GUI to exit.
# Run in a short-lived child so display libraries and timeouts stay isolated.
DISPLAY_PROBE = """import ctypes, os
for key, library, symbol in (
        ('DISPLAY', 'libX11.so.6', 'XOpenDisplay'),
        ('WAYLAND_DISPLAY', 'libwayland-client.so.0', 'wl_display_connect')):
    if key in os.environ:
        connect = getattr(ctypes.CDLL(library), symbol)
        connect.restype = ctypes.c_void_p
        if not connect(None):
            raise SystemExit(1)
"""


def desktop_command(pid, launcher, log):
    env, args = desktop_session(pid)
    # A transient user service survives logout from SSH and Steam ending its
    # original process group. Never enable a persistent service or autostart.
    detached = (any(os.environ.get(k) for k in ('SSH_CONNECTION', 'SSH_TTY', 'SSH_CLIENT'))
                or 'gamescope' in env.get('XDG_CURRENT_DESKTOP', '').lower()
                or 'SteamGameId' in env or 'SteamAppId' in env
                or any(env.get(k) != os.environ.get(k) for k in ('DISPLAY', 'WAYLAND_DISPLAY', 'XDG_SESSION_ID')))
    manager = ['/usr/bin/systemd-run', '--user', '--collect', '--quiet', '--service-type=exec']
    clean = ['/usr/bin/env', '-i', *(f'{key}={value}' for key, value in env.items())]
    probe = (manager + ['--wait', '--pipe', '--'] if detached else []) + clean
    try:
        sp.run([*probe, sys.executable, '-I', '-B', '-c', DISPLAY_PROBE], stdin=sp.DEVNULL,
               stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=6, check=True)
    except (OSError, sp.SubprocessError) as error:
        raise Pending('原图形会话不可访问，已保留原进程') from error
    prefix = manager + [f'--property=StandardOutput=append:{log}', '--'] if detached else []
    return [*prefix, *clean, launcher, *args]


def restart_desktop(pid, launcher, log, still_old, ready):
    if not os.access(launcher, os.X_OK) or not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        raise Pending('启动器或安全退出接口不可用')
    descriptor = os.pidfd_open(pid)
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open('ab') as stream:
            if not idle_sockets(pid, signaling_port=9099):
                raise Pending('可能存在远程桌面连接')
            command = desktop_command(pid, launcher, log)
            if not still_old() or not idle_sockets(pid, signaling_port=9099):
                raise Pending('可能存在远程会话或进程已变化')
            print(f'[RESTART] CrossDesk PID {pid}', flush=True)
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
            if not select.select([descriptor], [], [], 10)[0]:
                raise Pending('CrossDesk 没有退出，未强制结束')
            if ready():
                return
            child = sp.Popen(command, stdin=sp.DEVNULL, stdout=stream, stderr=sp.STDOUT,
                             start_new_session=True, cwd=Path.home())
    finally:
        os.close(descriptor)
    for _ in range(40):
        time.sleep(0.25)
        if ready():
            return
        if child.poll() not in (None, 0):
            break
    raise RuntimeError(f'CrossDesk 未能启动新版，请从应用菜单打开并查看 {log}')


def service_pid(unit, fragment):
    result = sp.run(['systemctl', '--user', 'show', unit, '-p', 'LoadState,ActiveState,MainPID,FragmentPath'],
                    text=True, capture_output=True, timeout=5)
    props = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if props.get('LoadState') == 'not-found' or props.get('ActiveState') == 'inactive':
        return None
    if props.get('ActiveState') == 'failed':
        raise Pending('服务上次运行失败，已保留停止状态')
    if (result.returncode or props.get('ActiveState') != 'active' or not props.get('MainPID', '').isdigit()
            or int(props['MainPID']) <= 0 or props.get('FragmentPath') != str(fragment)):
        raise Pending('无法核实 Workbench 用户服务状态或服务文件')
    return int(props['MainPID'])


def restart_service(unit, fragment, pid, ready):
    if service_pid(unit, fragment) != pid:
        raise Pending('用户服务在检查期间发生变化')
    print(f'[RESTART] {unit} PID {pid}', flush=True)
    # try-restart does not start a service that was stopped in the meantime.
    sp.run(['systemctl', '--user', 'try-restart', unit], check=True, timeout=50)
    for _ in range(45):
        # Type=simple can publish MainPID before execve and procfs access.
        try:
            new = service_pid(unit, fragment)
            if new and new != pid and ready(new):
                print(f'[OK] {unit} 已重启并核对运行版本（PID {new}）')
                return
        except (Pending, PermissionError, ProcessLookupError, FileNotFoundError):
            pass
        time.sleep(0.5)
    raise RuntimeError('Ollama 重启后未能确认新版已运行，请检查 wb ollama logs')
