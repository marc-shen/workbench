"""Proxy selection shared by Workbench downloads and upstream installers."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import time
import urllib.request


def environment(root=None, base=None):
    env = dict(os.environ if base is None else base)
    if env.get('PROFILE_DOWNLOAD_PROXY'):
        env.update(https_proxy=env['PROFILE_DOWNLOAD_PROXY'], http_proxy=env['PROFILE_DOWNLOAD_PROXY'])
    if any(env.get(key) for key in ('https_proxy', 'HTTPS_PROXY', 'all_proxy', 'ALL_PROXY')):
        return env
    root = Path(root or env.get('SOFTWARE_HOME') or Path.home() / 'Software')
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


def curl_command(root=None, *, partial=None):
    """Build the same bounded curl adapter for metadata and release assets."""
    root = Path(root or os.environ.get('SOFTWARE_HOME') or Path.home() / 'Software')
    command = [sys.executable, '-B', Path(__file__).with_name('installer_curl.py'),
               '--curl', shutil.which('curl') or 'curl', '--cache', root / 'cache/downloads']
    if partial is not None:
        command += ['--partial-path', partial]
    return [*command, '--']


def remote_git(command, *, env=None, timeout=60):
    """Retry only Git remote reads that failed during transport."""
    transient = ('unexpected eof', 'connection reset', 'connection timed out',
                 'could not resolve host', 'failed to connect', 'early eof',
                 'tls connect error', 'gnutls_handshake() failed', 'http/2 stream')
    for attempt in range(3):
        result = sp.run(command, capture_output=True, text=True, env=env, timeout=timeout)
        if not result.returncode or attempt == 2 or not any(
                pattern in result.stderr.lower() for pattern in transient):
            return result
        time.sleep(attempt + 1)
