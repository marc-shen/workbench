"""Read current-user Linux process state without requiring root, ps or lsof."""
import os
from pathlib import Path
import select
import signal
import subprocess as sp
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
                if listener and fields[1] == f'0100007F:{listener:04X}':
                    listener = None
                continue
            if not signaling_port or fields[3] != '01' or not fields[2].endswith(f':{signaling_port:04X}'):
                return False
            signaling_port = None
    return seen and listener is None and sockets == socket_ids(process)


def desktop_args(pid):
    process = PROC / str(pid)
    display = ('XDG_SESSION_ID', 'XDG_RUNTIME_DIR', 'DISPLAY', 'WAYLAND_DISPLAY')
    remote_or_game = ('SSH_CONNECTION', 'SSH_CLIENT', 'SSH_TTY', 'SteamAppId', 'SteamGameId')
    keys = display + remote_or_game + ('XDG_CURRENT_DESKTOP',)
    # Compare display identifiers only. Never replay another process's environment.
    env = {}
    for entry in (process / 'environ').read_bytes().split(b'\0'):
        key, _, value = entry.partition(b'=')
        if os.fsdecode(key) in keys:
            env[os.fsdecode(key)] = os.fsdecode(value)
    for session in (os.environ, env):
        if (any(session.get(k) for k in remote_or_game) or 'gamescope' in session.get('XDG_CURRENT_DESKTOP', '').lower()
                or not (session.get('DISPLAY') or session.get('WAYLAND_DISPLAY'))):
            raise Pending('需要在同一台设备的本地图形桌面处理，SSH 和游戏模式下保留原进程')
    if any(env.get(k) != os.environ.get(k) for k in display):
        raise Pending('当前图形会话与 CrossDesk 不一致')
    args = (process / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')[1:]
    if args not in ([], [b'--autostart']):
        raise Pending('CrossDesk 使用了自定义启动参数')
    return [os.fsdecode(arg) for arg in args]


def restart_desktop(pid, launcher, log, still_old, ready):
    if not os.access(launcher, os.X_OK) or not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        raise Pending('启动器或安全退出接口不可用')
    descriptor = os.pidfd_open(pid)
    try:
        args = desktop_args(pid)
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open('ab') as stream:
            if not idle_sockets(pid, signaling_port=9099) or not still_old():
                raise Pending('可能存在远程会话或进程已变化')
            print(f'[RESTART] CrossDesk PID {pid}', flush=True)
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
            if not select.select([descriptor], [], [], 10)[0]:
                raise Pending('CrossDesk 没有退出，未强制结束')
            if ready():
                return
            child = sp.Popen([launcher, *args], stdin=sp.DEVNULL, stdout=stream, stderr=sp.STDOUT,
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
