#!/usr/bin/env python3
"""Apply network repairs to an existing Mihomo installation, with rollback."""
import argparse
import copy
import datetime
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time
import urllib.request

from mihomo_dns import repair_network_settings, repair_linux_tun
from mihomo_setup import configuration_lock


def write(path, payload):
    temporary = path.with_name(path.name + '.repair-tmp')
    with open(temporary, 'wb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(payload)
    temporary.chmod(0o600)
    temporary.replace(path)


def service_active():
    return sp.run(['systemctl', '--user', 'is-active', '--quiet', 'mihomo']).returncode == 0


def restart():
    sp.run(['systemctl', '--user', 'restart', 'mihomo'], check=True, timeout=45)


def wait_ready(config):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    address = config.get('external-controller', '127.0.0.1:9090')
    host, port = address.rsplit(':', 1)
    if host in ('0.0.0.0', '::', '[::]'):
        host = '127.0.0.1'
    headers = {'Authorization': 'Bearer ' + config['secret']} if config.get('secret') else {}
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(f'http://{host}:{port}/configs', headers=headers)
            with opener.open(request, timeout=2) as response:
                current = json.load(response)
            if current.get('mode') == config.get('mode', 'rule') and \
                    current.get('tun', {}).get('enable', False) == config.get('tun', {}).get('enable', False):
                return
        except (OSError, ValueError):
            pass
        time.sleep(.5)
    raise RuntimeError('Mihomo did not restore the expected mode/TUN after repair')


@configuration_lock
def repair(root):
    import yaml
    if sys.platform == 'darwin':
        raise RuntimeError('Network repair currently supports existing Linux user services')
    path = root / 'config/mihomo/config.yaml'
    previous = path.read_bytes()
    config = yaml.safe_load(previous)
    if not isinstance(config, dict):
        raise RuntimeError('Invalid Mihomo configuration')
    candidate = copy.deepcopy(config)
    repair_network_settings(candidate)
    repair_linux_tun(candidate)
    if candidate == config:
        print('DNS 与 TUN 域名分流配置已是修复后的版本。')
        return
    stage = path.with_name('network-repair-candidate.yaml')
    write(stage, yaml.safe_dump(candidate, allow_unicode=True, sort_keys=False).encode())
    try:
        log_path = path.with_name('network-repair-validation.log')
        write(log_path, b'')
        with log_path.open('w') as log:
            sp.run([root / 'apps/mihomo/current/mihomo', '-t', '-d', path.parent, '-f', stage],
                   check=True, stdout=log, stderr=sp.STDOUT, timeout=120,
                   env=dict(os.environ, SAFE_PATHS=str(root / 'apps')))
        active = service_active()
        # A managed Deck supervisor may preserve a manual direct/TUN-off intent.
        expected = copy.deepcopy(candidate)
        intent = path.with_name('network-intent.json')
        if intent.exists():
            saved = json.loads(intent.read_text())
            expected['mode'] = saved['mode']
            expected.setdefault('tun', {})['enable'] = saved['tun']['enable']
        backup = root / 'backups' / ('mihomo-network-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        backup.mkdir(parents=True, mode=0o700)
        write(backup / 'config.yaml', previous)
        write(path, stage.read_bytes())
        try:
            if active:
                restart()
                wait_ready(expected)
        except Exception:
            write(path, previous)
            if active:
                restart()
            raise RuntimeError('Network repair activation failed; restored the previous configuration') from None
        from mihomo_dashboard import publish_dns
        publish_dns(root, candidate)
        print('已修复 DNS 与 TUN 域名分流；原配置备份：' + str(backup))
        print('服务已重新加载。' if active else '服务原本停止，未启动。')
    finally:
        stage.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, default=Path(os.environ.get('SOFTWARE_HOME', Path.home() / 'Software')))
    args = parser.parse_args()
    root = args.prefix.expanduser().resolve()
    try:
        import yaml
    except ImportError:
        helper = root / 'data/mihomo-helper-3.12/bin/python'
        if not helper.is_file() or Path(sys.executable) == helper:
            raise RuntimeError('Existing Mihomo YAML runtime is required')
        os.execv(str(helper), [str(helper), '-B', __file__, '--prefix', str(root)])
    if sys.platform == 'darwin':
        from macos_mihomo_recovery import MESSAGES, recover
        outcome = recover(root)
        print(MESSAGES[outcome])
        if outcome not in ('healthy', 'flushed', 'reloaded'):
            raise SystemExit(1)
    else:
        repair(root)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        raise SystemExit('mihomo network repair: ' + str(error))
