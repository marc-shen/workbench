"""Inspect and refresh an existing per-user macOS LaunchAgent."""
import os
from pathlib import Path
import re
import subprocess as sp
import time


def target(label):
    return f'gui/{os.getuid()}/{label}'


def job_pid(label, program):
    result = sp.run(['/bin/launchctl', 'print', target(label)], capture_output=True, text=True, timeout=5)
    if result.returncode:
        if 'Could not find service' in result.stderr:
            return None
        raise RuntimeError(f'无法查询 {label} 用户服务：{result.stderr.strip()}')
    pid = re.search(r'^\s*pid = (\d+)$', result.stdout, re.M)
    if not pid:
        return None
    if f'program = {program}' not in (line.strip() for line in result.stdout.splitlines()):
        raise RuntimeError(f'{label} 启动路径不符，保留原进程')
    return int(pid[1])


def inspect(pid, *args):
    result = sp.run(['/usr/sbin/lsof', '-nP', '-a', '-p', str(pid), *args],
                    capture_output=True, text=True, timeout=5)
    if result.returncode or result.stderr or not result.stdout.startswith(f'p{pid}\n'):
        raise RuntimeError(f'无法核实进程 {pid} 的运行状态')
    return result.stdout


def mapped_binary(pid):
    # A replaced .app may still have exactly the same pathname in ps and lsof.
    data = inspect(pid, '-d', 'txt', '-Ffin')
    match = re.match(r'p\d+\nftxt\ni(\d+)\nn([^\n]+)\n', data)
    if not match:
        raise RuntimeError(f'无法识别进程 {pid} 加载的程序文件')
    return Path(match[2]), int(match[1])


def idle_sockets(pid, *, signaling_port=None, listener=None):
    """Only accept listeners and at most one known CrossDesk signaling socket."""
    try:
        sockets = inspect(pid, '-i', '-FfPnT').split('\nf')[1:]
    except (RuntimeError, OSError, sp.TimeoutExpired):
        return False
    for socket in sockets:
        fields = socket.splitlines()
        if 'PTCP' not in fields:
            return False
        if 'TST=LISTEN' in fields:
            if any(f.startswith('TQR=') and f != 'TQR=0' for f in fields):
                return False
            if listener and 'n' + listener in fields:
                listener = None
            continue
        if (not signaling_port or 'TST=ESTABLISHED' not in fields or
                not any(f.startswith('n') and '->' in f and f.endswith(f':{signaling_port}') for f in fields)):
            return False
        signaling_port = None
    return bool(sockets) and listener is None


def restart(label, program, pid, ready, *, quit_app=None):
    """Avoid kickstart -k. Wait for normal exit and respect KeepAlive respawns."""
    if job_pid(label, program) != pid:
        raise RuntimeError(f'{label} 在检查期间状态已变化，已取消重启')
    print(f'[RESTART] {label} PID {pid}', flush=True)
    if quit_app:
        quit_app(pid)
    else:
        sp.run(['/bin/launchctl', 'kill', 'SIGTERM', target(label)], check=True, timeout=5)
    started = False
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        time.sleep(0.3)
        new = job_pid(label, program)
        if new is None and not started:
            sp.run(['/bin/launchctl', 'kickstart', target(label)], check=True, timeout=5)
            started = True
        elif new and new != pid and ready(new):
            print(f'[OK] {label} 已重启并核对运行文件（PID {new}）')
            return
    raise RuntimeError(f'{label} 重启后未能确认新版已运行，请检查服务状态')
