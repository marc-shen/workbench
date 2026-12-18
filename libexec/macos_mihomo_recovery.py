"""Recover the managed macOS TUN after a failed uplink transition."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import re
import socket
import ssl
import subprocess as sp
import time

import macos_lan as lan
from mihomo_runtime import API, private_json
from mihomo_setup import PENDING, configuration_lock


def stamp(line):
    try:
        return datetime.fromisoformat(line.split(b'"', 2)[1].decode('ascii')).timestamp()
    except (IndexError, ValueError, OverflowError, OSError):
        return 0


def stalled_after_switch(log, now):
    """Ignore expected errors while offline and in the first seconds of DHCP."""
    try:
        with log.open('rb') as stream:
            stream.seek(max(0, stream.seek(0, 2) - 2 * 1024 * 1024))
            tail = stream.read(2 * 1024 * 1024)
    except FileNotFoundError:
        return None
    lost = tail.rfind(b'[TUN] default interface lost by monitor')
    changed = tail.rfind(b'[TUN] default interface changed by monitor, => ')
    if lost < 0 or changed < lost or tail.rfind(b'Start initial configuration') > lost:
        return None
    lines = tail[tail.rfind(b'\n', 0, changed)+1:].splitlines()
    match = re.search(rb'=> (en[0-9]+)"', lines[0])
    restored = stamp(lines[0])
    if not match or not 12 <= now - restored <= 180:
        return None
    failures = []
    for line in lines[1:]:
        if b'level=warning' not in line or not (b'[TCP]' in line or b'[UDP]' in line):
            continue
        if not any(reason in line for reason in (b'i/o timeout', b'context deadline exceeded',
                                                b'interface not found', b'dns resolve failed')):
            continue
        when = stamp(line)
        if when >= restored + 5 and 0 <= now - when <= 60:
            failures.append(when)
    if len(failures) >= 6 and failures[-1] - failures[0] >= 5:
        return match[1].decode('ascii')


def uplink():
    """Identify a physical default route, even if the same Wi-Fi device was reused."""
    links = lan.snapshot()
    for name, gw, version in links.routes:
        for dev, addr in links.addresses:
            if dev == name and addr.version == version and not addr.ip.is_link_local:
                return dev, str(addr.ip), gw
    return None


def online(interface, version=4):
    # Darwin IP_BOUND_IF / IPV6_BOUND_IF. TLS only, no DNS lookup or redirect.
    if version == 6:
        family, level, option = socket.AF_INET6, socket.IPPROTO_IPV6, 125
        endpoints = [('2400:3200::1', 'dns.alidns.com'), ('2001:4860:4860::8888', 'dns.google')]
    else:
        family, level, option = socket.AF_INET, socket.IPPROTO_IP, 25
        endpoints = [('223.5.5.5', 'dns.alidns.com'), ('1.12.12.12', 'doh.pub')]
    for ip, host in endpoints:
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.settimeout(3)
                sock.setsockopt(level, option, socket.if_nametoindex(interface))
                sock.connect((ip, 443))
                with ssl.create_default_context().wrap_socket(sock, server_hostname=host):
                    return True
        except OSError:
            continue
    return False


def web_ok():
    # Exercise the system resolver and TUN, never a shell proxy or ~/.curlrc.
    def probe(url):
        try:
            result = sp.run(['/usr/bin/curl', '-q', '--noproxy', '*', '-s', '-o', '/dev/null',
                             '--max-time', '6', '-w', '%{http_code}', url],
                            text=True, capture_output=True, timeout=8)
            return result.returncode == 0 and result.stdout.startswith(('2', '3'))
        except (OSError, sp.SubprocessError):
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        return any(pool.map(probe, ['https://www.google.com/generate_204', 'https://github.com/robots.txt']))


def managed(api):
    cfg = api.request('GET', '/configs', timeout=3)
    tun = cfg.get('tun') or {}
    return cfg.get('mode') == 'rule' and tun.get('enable') is True and tun.get('device') == 'utun1024'


@configuration_lock
def recover(root, *, automatic=False, token=None, resumed=False):
    if token is None:
        token = lan.load(root, 'link.json')

    def valid():
        return lan.current(root, token) if token else not lan.private(root)

    if not valid():
        return 'paused'
    folder = root / 'config/mihomo'
    path = folder / 'config.yaml'
    marker = root / 'data/macos-network/last-recovery.json'
    if not path.is_file() or (folder / PENDING).exists():
        return 'skipped'
    expected = None
    cooling = False
    if automatic:
        now = time.time()
        cooling = marker.exists() and 0 <= now - marker.stat().st_mtime < 300
        if not resumed:
            if cooling:
                return 'skipped'
            expected = stalled_after_switch(root / 'logs/mihomo.log', now)
            if not expected:
                return 'skipped'
    api = API()
    if not managed(api):
        return 'skipped'
    link = uplink()
    if not link or (expected and link[0] != expected) or not valid():
        return 'unstable'
    working = web_ok()
    if not valid():
        return 'unstable'
    if working:
        return 'healthy'
    if cooling:
        return 'cooling'
    version = 6 if ':' in link[1] else 4
    if not online(link[0], version):
        return 'offline'
    if link != uplink() or not managed(api) or not valid():
        return 'unstable'
    private_json(marker, {'attempt': time.time()})
    api.request('POST', '/cache/dns/flush')
    if not valid():
        return 'unstable'
    working = web_ok()
    if not valid():
        return 'unstable'
    if working:
        return 'flushed'
    # Do not reopen a disabled TUN, change policy, or reload during roaming.
    import yaml
    try:
        config = yaml.safe_load(path.read_text())
    except yaml.YAMLError:
        return 'invalid'
    if (not isinstance(config, dict) or config.get('external-controller') != '127.0.0.1:9090'
            or not isinstance(config.get('tun'), dict) or config['tun'].get('device') != 'utun1024'
            or not isinstance(config.get('profile'), dict) or config['profile'].get('store-selected') is not True
            or (folder / PENDING).exists()):
        return 'invalid'
    if not valid() or not online(link[0], version) or link != uplink() or not managed(api) or not valid():
        return 'unstable'
    config['mode'] = 'rule'
    config['tun']['enable'] = True
    api.request('PUT', '/configs?force=true', {'payload': json.dumps(config, ensure_ascii=False)}, timeout=30)
    return 'reloaded' if valid() and managed(api) and web_ok() else 'failed'


MESSAGES = {
    'cooling': '网页暂时不可用，距上次修复不足五分钟，跳过重复修复',
    'paused': '私密传输或网络切换中，暂停修复',
    'healthy': '至少一个网页探测成功，未改动 Mihomo',
    'skipped': '未满足修复条件，请确认已配置订阅并启用规则模式和 TUN',
    'invalid': '已清理 DNS 缓存，未能确认配置有效或保留节点选择，跳过热加载',
    'unstable': '物理网络或运行状态已变，暂停修复',
    'offline': '无法确认物理网络已联网，请检查 Wi-Fi 或认证页面',
    'flushed': '清理 Mihomo DNS 缓存后网页探测恢复',
    'reloaded': '热加载 Mihomo 配置后网页探测恢复',
    'failed': '网页探测仍失败，请检查当前代理节点和上游网络',
}


def monitor(root, *, token=None, resumed=False):
    try:
        outcome = recover(root, automatic=True, token=token, resumed=resumed)
        if token and outcome == 'offline' and lan.current(root, token):
            lan.record(root, token, 'unconfirmed', 1)
        if outcome == 'skipped':
            return
        message = MESSAGES[outcome]
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        message = '检查失败 ' + type(error).__name__
    print(f'{datetime.now().isoformat(timespec="seconds")} Mihomo 切网检查 {message}', flush=True)
