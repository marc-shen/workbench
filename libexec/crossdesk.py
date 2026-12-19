#!/usr/bin/env python3
"""Install CrossDesk's latest stable GitHub PKG/DEB and verify the running app."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess as sp
import sys
import tarfile

import mac_runtime
import linux_runtime as linux
from software import atomic_link, install_environment, receipt, resolve, run
from download_network import curl_command, environment

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'lib'))
from workbench.platforms import detect

UPSTREAM = 'kunkundi/crossdesk'
API = f'https://api.github.com/repos/{UPSTREAM}/releases/latest'
MAC_APP = Path('/Applications/CrossDesk.app')
# Linux releases bundle Slint, but depend on these desktop/runtime libraries.
# Keep them in a private environment on Fedora/SteamOS, never alter SteamOS root.
RUNTIME = {name: '*' for name in (
    'libgl', 'zlib', 'freetype', 'expat', 'pulseaudio-client', 'dbus', 'libxcb',
    'xorg-libx11', 'xorg-libxext', 'xorg-libxrender', 'xorg-libxft',
    'xorg-libxtst', 'xorg-libxrandr', 'xorg-libxfixes', 'xorg-libxcursor',
    'xorg-libxi', 'libstdcxx', 'libgcc', 'libxkbcommon', 'wayland', 'alsa-lib', 'libfuse')}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def latest():
    result = sp.run([*curl_command(), '-fsSL', '--max-time', '45', API],
                    capture_output=True, text=True, env=environment())
    # Public API limits are low on shared networks. Reuse gh authentication if available.
    if result.returncode and shutil.which('gh'):
        result = sp.run(['gh', 'api', f'repos/{UPSTREAM}/releases/latest'],
                        capture_output=True, text=True)
    if result.returncode:
        from github_release import from_web
        return from_web(UPSTREAM)
    data = json.loads(result.stdout)
    if data.get('draft') or data.get('prerelease'):
        raise RuntimeError('GitHub 返回了非正式版，停止安装')
    return data


def select_asset(release, host, machine):
    tag = release['tag_name']
    if not re.fullmatch(r'v?\d[\w.+-]*', tag):
        raise RuntimeError('不支持的 CrossDesk 版本名称：' + tag)
    arch = {'arm64': 'arm64', 'aarch64': 'arm64',
            'x86_64': 'x64' if host == 'macos' else 'amd64'}.get(machine)
    if not arch:
        raise RuntimeError('CrossDesk 官方没有此架构安装包：' + machine)
    name = f'crossdesk-{"macos" if host == "macos" else "linux"}-{arch}-{tag}'
    name += '.pkg' if host == 'macos' else '.deb'
    matches = [a for a in release['assets'] if a['name'] == name]
    if len(matches) != 1:
        raise RuntimeError('最新正式版缺少官方安装包：' + name)
    asset = matches[0]
    expected = asset.get('digest') or ''
    if not re.fullmatch(r'sha256:[0-9a-fA-F]{64}', expected):
        raise RuntimeError('官方安装包缺少有效 SHA256：' + name)
    if asset['browser_download_url'] != f'https://github.com/{UPSTREAM}/releases/download/{tag}/{name}':
        raise RuntimeError('安装包地址不属于 CrossDesk 官方 GitHub Release')
    return asset, expected.split(':')[1].lower()


def download(root, asset, expected):
    package = root / 'downloads/crossdesk' / asset['name']
    package.parent.mkdir(parents=True, exist_ok=True)
    if package.is_file() and digest(package) == expected:
        print('[SKIP] 复用已校验安装包', flush=True)
        return package
    partial = package.with_suffix(package.suffix + '.part')
    command = [*curl_command(root, partial=str(partial) + '.download'),
               '-fsSL', '--max-time', '300', '--proto', '=https', '--proto-redir', '=https',
               '--output', str(partial), asset['browser_download_url']]
    run(command, env=environment(root))
    if digest(partial) != expected:
        partial.unlink()
        raise RuntimeError('CrossDesk SHA256 不匹配；已移除损坏下载，请重试')
    partial.replace(package)
    return package


def extract_deb(package, destination):
    """Read the small ar container without requiring dpkg/ar on SteamOS."""
    with package.open('rb') as stream:
        if stream.read(8) != b'!<arch>\n':
            raise RuntimeError('无效 DEB 安装包')
        while header := stream.read(60):
            if len(header) != 60 or header[58:] != b'`\n':
                raise RuntimeError('损坏的 DEB 文件头')
            size = int(header[48:58].strip())
            name = header[:16].decode('ascii').strip().rstrip('/')
            if name in ('data.tar.xz', 'data.tar.gz', 'data.tar'):
                payload = stream.read(size)
                if len(payload) != size:
                    raise RuntimeError('DEB 数据不完整')
                with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
                    # Python 3.12's data filter rejects escaping links and special files.
                    archive.extractall(destination, filter='data')
                return
            stream.seek(size + size % 2, 1)
    raise RuntimeError('DEB 中没有支持的数据归档（tar/xz/gz）')


def runtime_env(app):
    return dict(os.environ, LD_LIBRARY_PATH=str(app / 'payload/usr/lib/crossdesk') + ':' +
                str(app / '.pixi/envs/default/lib'), LD_PRELOAD='', LD_AUDIT='')


def verify_linux(directory, env=None):
    for name in ('crossdesk-bin', 'crossdesk_updater'):
        binary = directory / name
        if not os.access(binary, os.X_OK):
            raise RuntimeError('CrossDesk 安装缺少可执行文件：' + str(binary))
        result = sp.run(['ldd', '-r', str(binary)], env=env, capture_output=True, text=True)
        report = result.stdout + result.stderr
        if result.returncode or re.search(r'not found|undefined symbol:|version .+ not found', report):
            raise RuntimeError('CrossDesk 运行依赖检查失败：\n' + report.strip())


def installed(root, host):
    if host == 'macos':
        return os.access(MAC_APP / 'Contents/MacOS/CrossDesk', os.X_OK)
    if host in ('ubuntu', 'debian'):
        if not os.access('/usr/lib/crossdesk/crossdesk-bin', os.X_OK):
            return False
        result = sp.run(['dpkg-query', '-W', '-f=${Status}', 'crossdesk'], capture_output=True, text=True)
        return result.returncode == 0 and result.stdout == 'install ok installed'
    return (root / 'apps/crossdesk/current/receipt.json').is_file() and os.access(root / 'bin/crossdesk', os.X_OK)


def version(root, host):
    if host == 'macos':
        info = MAC_APP / 'Contents/Info.plist'
        if info.is_file():
            with info.open('rb') as stream:
                return str(plistlib.load(stream).get('CFBundleShortVersionString', '?'))
    elif host in ('ubuntu', 'debian'):
        result = sp.run(['dpkg-query', '-W', '-f=${Version}', 'crossdesk'], capture_output=True, text=True)
        if result.returncode == 0:
            return result.stdout.strip()
    record = root / 'apps/crossdesk/current/receipt.json'
    return json.loads(record.read_text()).get('version', '?') if record.is_file() else '?'


def check(root, host):
    if not installed(root, host):
        return False
    if host in ('ubuntu', 'debian'):
        verify_linux(Path('/usr/lib/crossdesk'), dict(os.environ, LD_LIBRARY_PATH='/usr/lib/crossdesk',
                                                    LD_PRELOAD='', LD_AUDIT=''))
    elif host != 'macos':
        app = (root / 'apps/crossdesk/current').resolve()
        verify_linux(app / 'payload/usr/lib/crossdesk', runtime_env(app))
    return True


def desktop_quote(value):
    # Desktop Exec has its own quoting rules; this is not shell quoting.
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%') + '"'


def write_launcher(app, migrate=False):
    binary = app / 'payload/usr/lib/crossdesk/crossdesk-bin'
    launch = app / 'launch/crossdesk'
    launch.parent.mkdir(exist_ok=True)
    # Gamescope's virtual X11 display can report a DPI that makes the fixed
    # connection window larger than the screen. Let Gamescope scale it once.
    header = '#!/bin/sh\nset -e\n'
    gamescope = ('if [ "${XDG_CURRENT_DESKTOP:-}" = gamescope ]; then\n'
                 '    export WINIT_X11_SCALE_FACTOR="${WINIT_X11_SCALE_FACTOR:-1}"\n'
                 'fi\n')
    command = ('export LD_LIBRARY_PATH=' + shlex.quote(runtime_env(app)['LD_LIBRARY_PATH']) + '\n'
               'exec ' + shlex.quote(str(binary)) + ' "$@"\n')
    # Only migrate the previous generated script, preserving local edits.
    if migrate and (not launch.is_file() or launch.read_bytes() != (header + command).encode()):
        return
    launch.write_text(header + gamescope + command)
    launch.chmod(0o755)


def portable(root, package, tag, expected):
    work, _ = resolve(root, 'crossdesk', RUNTIME)
    app = install_environment(root, 'crossdesk', tag + '-' + expected[:12], work)
    extract_deb(package, app / 'payload')
    verify_linux(app / 'payload/usr/lib/crossdesk', runtime_env(app))
    write_launcher(app)
    return app


def publish_portable(root, app):
    atomic_link(app, root / 'apps/crossdesk/current', root)
    atomic_link(root / 'apps/crossdesk/current/launch/crossdesk', root / 'bin/crossdesk', root)
    directory = Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local/share'))) / 'applications'
    directory.mkdir(parents=True, exist_ok=True)
    for source in (app / 'payload/usr/share/applications').glob('crossdesk*.desktop'):
        lines = source.read_text().splitlines()
        icon = root / 'apps/crossdesk/current/payload/usr/share/icons/hicolor/256x256/apps/crossdesk.png'
        lines = ['Exec=' + desktop_quote(root / 'bin/crossdesk') if s.startswith('Exec=') else
                 'Icon=' + str(icon) if s.startswith('Icon=') else s for s in lines]
        (directory / source.name).write_text('\n'.join(lines) + '\n')


def install(root, host, update=False):
    try:
        ready = check(root, host)
    except RuntimeError as error:
        print('[REPAIR] ' + str(error), flush=True)
        ready = False
    if ready and host == 'steamdeck':
        write_launcher((root / 'apps/crossdesk/current').resolve(), migrate=True)
    if ready and not update:
        print('[SKIP] CrossDesk 已安装；更新请运行 wb crossdesk upgrade')
        return
    print('[CROSSDESK 1/4] 获取官方 GitHub 最新正式版', flush=True)
    release = latest()
    asset, expected = select_asset(release, host, platform.machine())
    tag = release['tag_name']
    if ready and version(root, host).removeprefix('v') == tag.removeprefix('v'):
        print('[SKIP] CrossDesk 已是最新正式版：' + tag)
        return
    print('[CROSSDESK 2/4] 下载并校验 SHA256：' + asset['name'], flush=True)
    package = download(root, asset, expected)
    print('[CROSSDESK 3/4] 安装 ' + tag, flush=True)
    if host == 'macos':
        run(['/usr/sbin/pkgutil', '--check-signature', package])
        run(['/usr/sbin/spctl', '--assess', '--type', 'install', package])
        run(['/usr/bin/sudo', '/usr/sbin/installer', '-verboseR', '-pkg', package, '-target', '/'])
    elif host in ('ubuntu', 'debian'):
        # Official recommendations include the very large CUDA toolkit; keep those optional.
        run(['sudo', 'apt-get', 'install', '-y', '--no-install-recommends', package])
    else:
        app = portable(root, package, tag, expected)
    print('[CROSSDESK 4/4] 检查安装并记录版本', flush=True)
    if host in ('macos', 'ubuntu', 'debian'):
        if not check(root, host):
            raise RuntimeError('官方安装器完成，但 CrossDesk 安装检查未通过')
        if version(root, host).removeprefix('v') != tag.removeprefix('v'):
            raise RuntimeError('官方安装器完成，但 CrossDesk 实际版本与下载版本不一致')
        app = root / 'apps/crossdesk' / (tag + '-' + expected[:12])
        app.mkdir(parents=True, exist_ok=True)
    record = dict(name='crossdesk', version=tag, backend='official-pkg' if host == 'macos' else
                  'official-deb' if host in ('ubuntu', 'debian') else 'official-deb-user',
                  url=asset['browser_download_url'], sha256=expected)
    if (app / 'pixi.lock').is_file():
        record['lock_sha256'] = digest(app / 'pixi.lock')
    receipt(app, record)
    if host in ('macos', 'ubuntu', 'debian'):
        atomic_link(app, root / 'apps/crossdesk/current', root)
    else:
        publish_portable(root, app)
    print('[OK] CrossDesk ' + tag + '；首次使用请从应用菜单打开并授予所需权限。')


def quit_mac_app(pid):
    # CrossDesk ignores SIGTERM. Ask AppKit to quit this instance normally.
    script = '''ObjC.import("AppKit")
function run(argv) {
    const app = $.NSRunningApplication.runningApplicationWithProcessIdentifier(Number(argv[0]))
    if (ObjC.unwrap(app.bundleIdentifier) !== "cn.crossdesk.app" || !app.terminate)
        throw Error("CrossDesk 未接受退出请求")
}'''
    sp.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', script, str(pid)], check=True, timeout=5)


def mac_status(action):
    program = MAC_APP / 'Contents/MacOS/CrossDesk'
    pid = mac_runtime.job_pid('CrossDesk', program)
    processes = sp.check_output(['/bin/ps', '-U', str(os.getuid()), '-o', 'pid=,comm='],
                                text=True, timeout=5)
    running = [int(parts[0]) for line in processes.splitlines()
               if len(parts := line.split(None, 1)) == 2 and parts[1] == str(program)]
    if not running and not pid:
        print('CrossDesk 未运行，保留关闭状态')
        return 0
    expected = (program, program.stat().st_ino)
    loaded = [mac_runtime.mapped_binary(p) for p in running]
    if loaded and all(item == expected for item in loaded) and action != 'restart':
        print(f'CrossDesk 运行文件与安装版本一致（PID {running[0]}）')
        return 0
    if not pid or running != [pid] or loaded[0][0] != program:
        print('[PENDING] 无法确认 CrossDesk 由登录服务独立管理，请手动退出后重新打开')
        return 2
    if action == 'check':
        print(f'[PENDING] CrossDesk PID {pid} 仍加载旧文件，空闲时运行 wb crossdesk restart')
        return 2
    if os.environ.get('SSH_CONNECTION') or not mac_runtime.idle_sockets(pid, signaling_port=9099):
        print('[PENDING] CrossDesk 可能有远程会话，请在本机空闲时运行 wb crossdesk restart')
        return 2
    mac_runtime.restart('CrossDesk', program, pid, lambda new: mac_runtime.mapped_binary(new) == expected,
                        quit_app=quit_mac_app)
    return 0


def linux_status(root, host, action):
    portable = host in ('steamdeck', 'fedora')
    parent = root / 'apps/crossdesk'
    relative = Path('payload/usr/lib/crossdesk/crossdesk-bin')
    program = parent / 'current' / relative if portable else Path('/usr/lib/crossdesk/crossdesk-bin')
    launcher = root / 'bin/crossdesk' if portable else Path('/usr/bin/crossdesk')

    def instances():
        found = {}
        for pid, path in linux.processes('crossdesk-bin'):
            if portable:
                if path.is_relative_to(parent) and path.relative_to(parent).parts[1:] == relative.parts:
                    found[pid] = path
            elif path == program:
                found[pid] = path
        return found

    def ready():
        active = instances()
        if not active:
            return False
        if len(active) != 1 or not linux.matches(next(iter(active)), program):
            raise linux.Pending('检测到其他 CrossDesk 实例')
        return True

    try:
        running = instances()
        if not running:
            print('CrossDesk 未运行，保留关闭状态')
            return 0
        if action != 'restart' and all(linux.matches(p, program) for p in running):
            print('CrossDesk 运行文件与安装版本一致')
            return 0
        if len(running) != 1:
            raise linux.Pending('检测到多个实例')
        pid = next(iter(running))
        if action == 'check':
            raise linux.Pending(f'PID {pid} 仍加载旧文件')

        def still_old():
            return instances() == running and (action == 'restart' or not linux.matches(pid, program))

        linux.restart_desktop(pid, launcher, root / 'logs/crossdesk.log', still_old, ready)
        print('[OK] CrossDesk 已重启并核对运行文件')
        return 0
    except (linux.Pending, PermissionError, ProcessLookupError, FileNotFoundError) as error:
        print(f'[PENDING] CrossDesk {error}，空闲时在本机桌面运行 wb crossdesk restart 或手动重开')
        return 2


def runtime_status(root, host, action):
    return mac_status(action) if host == 'macos' else linux_status(root, host, action)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['list', 'check', 'install', 'update', 'restart'])
    args = parser.parse_args()
    root = Path(os.environ.get('SOFTWARE_HOME', str(Path.home() / 'Software'))).expanduser().resolve()
    host = detect()
    if args.action == 'restart':
        if not check(root, host):
            raise RuntimeError('CrossDesk 未安装')
        return runtime_status(root, host, 'restart')
    if args.action in ('list', 'check'):
        ready = check(root, host) if args.action == 'check' else installed(root, host)
        if ready and args.action == 'check':
            print('CrossDesk 已安装 ' + version(root, host))
            return runtime_status(root, host, 'check')
        print(('[OK] ' if ready else '[MISSING] ') + 'CrossDesk ' + (version(root, host) if ready else ''))
        print('位置：', MAC_APP if host == 'macos' else '/usr/bin/crossdesk' if host in ('ubuntu', 'debian') else root / 'bin/crossdesk')
        return int(args.action == 'check' and not ready)
    install(root, host, update=args.action == 'update')
    if args.action == 'update':
        return runtime_status(root, host, 'upgrade')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, sp.SubprocessError, tarfile.TarError) as error:
        print('crossdesk: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
