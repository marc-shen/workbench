#!/usr/bin/env python3
"""User-scoped official AI CLI installers; never install Node or invoke sudo."""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import urllib.request

from software import atomic_link, receipt, run

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'lib'))
from workbench.data import read


def configuration(name):
    return read(REPO / 'components' / name / 'component.toml')['install']


def native_path(root, name):
    if name == 'claude-code':
        return Path.home() / '.local/bin/claude'
    if name == 'opencode':
        return Path.home() / '.opencode/bin/opencode'
    return root / 'apps/codex/upstream/bin/codex'


def environment():
    env = dict(os.environ)
    # These installers must not inherit an unrelated release or daemon-only mode.
    for key in ('VERSION', 'CODEX_RELEASE', 'CODEX_INSTALL_DAEMON_ONLY',
                'CODEX_INSTALL_DEFER_SELECTION', 'CODEX_UPDATE_FROM_RELEASE'):
        env.pop(key, None)
    env['DISABLE_AUTOUPDATER'] = '1'
    env.setdefault('SHELL', '/bin/bash')
    if env.get('PROFILE_DOWNLOAD_PROXY'):
        env['https_proxy'] = env['PROFILE_DOWNLOAD_PROXY']
        env['http_proxy'] = env['PROFILE_DOWNLOAD_PROXY']
    return env


def download_environment(root):
    env = environment()
    if any(env.get(key) for key in ('https_proxy', 'HTTPS_PROXY', 'all_proxy', 'ALL_PROXY')):
        return env
    # Send domain names to the local proxy instead of inheriting poisoned system
    # DNS from a TUN-excluded LAN resolver. Respect explicit proxy/direct intent.
    if not (root / 'config/mihomo/config.yaml').is_file():
        return env
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open('http://127.0.0.1:9090/configs', timeout=1) as response:
            config = json.load(response)
        port = config.get('mixed-port')
        if config.get('mode') in ('rule', 'global') and type(port) is int and 0 < port < 65536:
            proxy = f'http://127.0.0.1:{port}'
            env.update(https_proxy=proxy, http_proxy=proxy)
    except (OSError, ValueError):
        pass
    return env


def version(binary):
    if not os.access(binary, os.X_OK):
        return None
    try:
        result = sp.run([str(binary), '--version'], env=environment(),
                        capture_output=True, text=True, timeout=30)
    except (OSError, sp.TimeoutExpired):
        return None
    if result.returncode:
        return None
    match = re.search(r'\bv?(\d+\.\d+\.\d+(?:[-+][\w.-]+)?)', result.stdout)
    return match.group(1) if match else None


def record(root, name):
    path = root / 'apps' / name / 'current/receipt.json'
    return json.loads(path.read_text()) if path.is_file() else {}


def locate(root, name, spec):
    saved = record(root, name)
    if saved:
        # A broken managed install must not be masked by an unrelated PATH entry.
        return Path(saved['binary']), saved
    native = native_path(root, name)
    if native.exists() or native.is_symlink():
        return native, {}
    found = shutil.which(spec['command'])
    if found:
        candidate = Path(found).absolute()
        # Never adopt our own launcher as its own target after losing a receipt.
        if candidate != root / 'bin' / spec['command'] and not candidate.resolve().is_relative_to(root / 'apps' / name):
            return candidate, {}
    return native, {}


def publish(root, name, spec, binary, installed_version, backend, script_hash=None, source_url=None):
    directory = root / 'apps' / name
    directory.mkdir(parents=True, exist_ok=True)
    app = Path(tempfile.mkdtemp(prefix=installed_version + '-', dir=directory))
    launch = app / 'launch' / spec['command']
    launch.parent.mkdir()
    # Preserve the upstream launcher path: Codex also installs companion binaries.
    launch.write_text('#!/bin/sh\nset -e\n' +
                      ('export DISABLE_AUTOUPDATER=1\n' if name == 'claude-code' else '') +
                      'exec ' + shlex.quote(str(binary)) + ' "$@"\n')
    launch.chmod(0o755)
    data = dict(name=name, version=installed_version, backend=backend, binary=str(binary),
                url=source_url or spec['url'], channel=spec['channel'], installer_sha256=script_hash)
    receipt(app, data)
    atomic_link(app, directory / 'current', root)
    atomic_link(directory / 'current/launch' / spec['command'], root / 'bin' / spec['command'], root)


def download_installer(root, name, spec):
    directory = root / 'downloads' / name
    directory.mkdir(parents=True, exist_ok=True)
    sources = [(spec['url'], 'install.sh')]
    if spec.get('fallback_url'):
        sources.append((spec['fallback_url'], 'install-fallback.sh'))
    for index, (url, filename) in enumerate(sources):
        script = directory / filename
        partial = script.with_name(filename + '.download')
        try:
            run(['curl', '-fL', '--retry', '3', '--retry-all-errors', '--retry-max-time', '180',
                 '--connect-timeout', '15', '--max-time', '60', '--speed-limit', '1024', '--speed-time', '20',
                 '--proto', '=https', '--proto-redir', '=https', '--output', partial, url],
                env=download_environment(root))
            # Do not execute an HTML error page returned with HTTP 200.
            payload = partial.read_bytes()
            if not payload.startswith(b'#!'):
                title = re.search(r'<title[^>]*>(.*?)</title>', payload[:65536].decode('utf-8', errors='replace'),
                                  re.IGNORECASE | re.DOTALL)
                detail = ('；收到 HTML 页面：' + ' '.join(html.unescape(title.group(1)).split())[:160]) if title else ''
                raise RuntimeError('官方安装脚本格式异常' + detail + '。请检查网络/代理与服务可用地区；下载文件：' + str(partial))
            run([spec['shell'], '-n', partial])
            partial.replace(script)
            return script
        except (RuntimeError, OSError, sp.SubprocessError) as error:
            if index + 1 == len(sources):
                raise
            print('[RETRY] ' + str(error) + '\n尝试另一官方来源：' + sources[index + 1][0], flush=True)


def run_installer(root, name, spec, script):
    env = download_environment(root)
    target = native_path(root, name)
    if name == 'codex':
        env.update(CODEX_INSTALL_DIR=str(target.parent), CODEX_NON_INTERACTIVE='1')
    if script.name == 'install-fallback.sh':
        env.update(spec.get('fallback_env', {}))
    # Upstream sees its destination on PATH and does not need to edit shell rc files.
    env['PATH'] = str(target.parent) + os.pathsep + env.get('PATH', os.defpath)
    curl = shutil.which('curl') or ('/usr/bin/curl' if os.access('/usr/bin/curl', os.X_OK) else None)
    if not curl:
        raise RuntimeError('curl is required for official installers')
    # Scope the adapter to this installer process tree. Never edit upstream
    # scripts or the user's curlrc, and keep metadata stdout free of progress.
    with tempfile.TemporaryDirectory(prefix='workbench-installer-') as tmp:
        wrapper = Path(tmp) / 'curl'
        command = [sys.executable, '-B', str(REPO / 'libexec/installer_curl.py'),
                   '--curl', curl, '--cache', str(root / 'cache/ai-downloads'), '--']
        wrapper.write_text('#!/bin/sh\nexec ' + shlex.join(command) + ' "$@"\n')
        wrapper.chmod(0o700)
        env['PATH'] = tmp + os.pathsep + env['PATH']
        if env.get('https_proxy'):
            print('[DOWNLOAD] 使用已配置的代理；程序下载支持重试、续传和进度显示。', flush=True)
        run([spec['shell'], script, *spec.get('args', [])], env=env, cwd=script.parent,
            stdin=sp.DEVNULL)


def install(root, name, spec, update=False, migrate_v1=False):
    binary, saved = locate(root, name, spec)
    installed_version = version(binary)
    if installed_version and not update:
        expected = root / 'apps' / name / 'current/launch' / spec['command']
        entry = root / 'bin' / spec['command']
        if not saved or not entry.is_symlink() or entry.resolve() != expected.resolve():
            publish(root, name, spec, binary, installed_version,
                    saved.get('backend', 'existing'), saved.get('installer_sha256'), saved.get('url'))
        print(f'[SKIP] {name} {installed_version} 已安装；更新请运行 wb {name} update')
        return
    if name == 'opencode' and not migrate_v1:
        # Check the upstream destination too, even if PATH currently selects V2.
        versions = [installed_version, version(native_path(root, name))]
        if any(v and v.startswith('1.') for v in versions):
            raise RuntimeError('检测到 OpenCode V1；迁移至官方 V2 请显式运行 '
                               'wb opencode update --migrate-v1（保留原有配置与数据）')
    print(f'[INSTALL] {name}：下载并运行官方安装器（{spec["channel"]}）', flush=True)
    script = download_installer(root, name, spec)
    target = native_path(root, name)
    # OpenCode replaces a single executable in place. Keep a recovery copy until
    # the new binary passes its probe. Other installers manage version directories.
    backup = None
    if name == 'opencode' and target.is_file():
        descriptor, filename = tempfile.mkstemp(prefix='opencode.previous-', dir=script.parent)
        os.close(descriptor)
        backup = Path(filename)
        backup.unlink()
        shutil.copy2(target, backup, follow_symlinks=False)
    try:
        run_installer(root, name, spec, script)
        installed_version = version(target)
        if not installed_version:
            raise RuntimeError('官方安装器完成，但 --version 检查失败：' + str(target))
        if name == 'opencode' and installed_version.startswith('1.'):
            raise RuntimeError('官方 V2 安装入口返回了 V1，停止发布')
    except BaseException:
        if backup:
            backup.replace(target)
            print('[RESTORE] 已恢复 OpenCode 原可执行文件', flush=True)
        raise
    publish(root, name, spec, target, installed_version, 'official-installer',
            hashlib.sha256(script.read_bytes()).hexdigest(),
            spec.get('fallback_url') if script.name == 'install-fallback.sh' else spec['url'])
    if backup:
        backup.unlink()
    print(f'[OK] {name} {installed_version}；首次使用请运行 {spec["command"]} 完成登录。')


def inspect(root, name, spec, probe=False):
    binary, saved = locate(root, name, spec)
    installed_version = version(binary) if probe or not saved else saved.get('version')
    ready = os.access(binary, os.X_OK) and bool(installed_version)
    entry = root / 'bin' / spec['command']
    if probe and saved:
        expected = root / 'apps' / name / 'current/launch' / spec['command']
        ready = ready and entry.is_symlink() and entry.resolve() == expected.resolve() and version(entry) == installed_version
    print(f'[{"OK" if ready else "MISSING"}] {name} {installed_version or "-"}')
    print('渠道：', saved.get('backend', 'existing' if ready else 'official-installer'))
    print('位置：', binary)
    if saved and not probe:
        print('版本为上次记录；实时检查请运行 wb ' + name + ' check')
    if name == 'opencode' and installed_version and installed_version.startswith('1.'):
        print('已有 V1 已保留；迁移请运行 wb opencode update --migrate-v1')
    return int(probe and not ready)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', choices=['claude-code', 'opencode', 'codex'])
    parser.add_argument('action', choices=['install', 'update', 'check', 'list'])
    parser.add_argument('--migrate-v1', action='store_true')
    args = parser.parse_args()
    if args.migrate_v1 and (args.name != 'opencode' or args.action != 'update'):
        parser.error('--migrate-v1 仅用于 opencode update')
    root = Path(os.environ.get('SOFTWARE_HOME', str(Path.home() / 'Software'))).expanduser().resolve()
    spec = configuration(args.name)
    if args.action in ('list', 'check'):
        return inspect(root, args.name, spec, probe=args.action == 'check')
    install(root, args.name, spec, update=args.action == 'update', migrate_v1=args.migrate_v1)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, sp.SubprocessError) as error:
        print('ai-cli: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
