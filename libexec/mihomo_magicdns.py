"""Scope the MagicDNS upstream to Tailscale and verify real A records."""
import ipaddress
import json
import re
import subprocess as sp
import sys
import time
from urllib.parse import urlencode

from mihomo_runtime import API
from tailscale_settings import preferences

DNS_IP = '100.100.100.100'
TAILNET = ipaddress.ip_network('100.64.0.0/10')
POLICY = '+.ts.net'


def output(command):
    return sp.run(command, check=True, capture_output=True, text=True, timeout=5).stdout


def mac_interface(addresses):
    """Do not mistake another VPN, the default uplink or Mihomo for Tailscale."""
    try:
        route = output(['/sbin/route', '-n', 'get', DNS_IP])
        match = re.search(r'^\s*interface:\s*(utun[0-9]+)\s*$', route, re.M)
        if not match or match[1] == 'utun1024':
            return None
        device = match[1]
        info = output(['/sbin/ifconfig', device])
        for ip in re.findall(r'^\s*inet\s+([0-9.]+)\s', info, re.M):
            if ip in addresses and ipaddress.ip_address(ip) in TAILNET:
                return device
    except (OSError, sp.SubprocessError, ValueError):
        return None


def deck_interface():
    # The managed daemon creates tailscale0 even if it starts after Mihomo.
    try:
        route = json.loads(output(['ip', '-j', 'route', 'get', DNS_IP]))[0]
        device = route['dev']
        if re.fullmatch(r'tailscale[0-9]+', device) and ipaddress.ip_address(route['prefsrc']) in TAILNET:
            return device
    except (OSError, sp.SubprocessError, ValueError, KeyError, IndexError, TypeError):
        pass
    return 'tailscale0'


def configure_deck(config):
    if not config.get('dns', {}).get('enable'):
        return
    device = deck_interface()
    configure(config, device)
    excluded = config['tun'].setdefault('exclude-interface', [])
    if device not in excluded:
        excluded.append(device)


def configure(config, device):
    dns = config.get('dns', {})
    if not dns.get('enable'):
        return False
    # Never send private names through a physical uplink when the VPN is down.
    server = f'udp://{DNS_IP}:53#{device}' if device else 'rcode://refused'
    policy = dns.setdefault('nameserver-policy', {})
    if policy.get(POLICY) == server:
        return False
    policy[POLICY] = server
    return True


def target(status):
    """Prefer a same-tailnet peer. A single-device network can query itself."""
    suffix = (status['CurrentTailnet'].get('MagicDNSSuffix') or '').rstrip('.').lower()
    if not suffix.endswith('.ts.net'):
        return None
    peers = (status.get('Peer') or {}).values()
    for node in [*sorted(peers, key=lambda p: not p.get('Online')), status.get('Self') or {}]:
        name = (node.get('DNSName') or '').rstrip('.').lower()
        short, _, domain = name.partition('.')
        if domain != suffix or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', short):
            continue
        for address in node.get('TailscaleIPs') or []:
            if ipaddress.ip_address(address) in TAILNET:
                return name, address


def system_addresses(name):
    # Run the native resolver with a deadline (also works without dig on Deck).
    code = ('import socket,sys; '
            'print(*{r[4][0] for r in socket.getaddrinfo(sys.argv[1], None, socket.AF_INET)})')
    return set(output([sys.executable, '-c', code, name]).split())


def issues(command, tun, *, native_dns=True):
    try:
        status = json.loads(output([*command, 'status', '--json']))
        if status.get('BackendState') != 'Running':
            print('MagicDNS: 跳过，Tailscale 未连接')
            return []
        if not (status.get('CurrentTailnet') or {}).get('MagicDNSEnabled'):
            print('MagicDNS: 跳过，当前网络未启用 MagicDNS')
            return []
        probe = target(status)
        if not probe:
            return ['MagicDNS 无法找到可验证的设备域名和 IPv4 地址']
        name, expected = probe
        accept = preferences(command)['CorpDNS']
    except (OSError, sp.SubprocessError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return ['MagicDNS 无法读取 Tailscale 状态或 DNS 设置']
    failures = []
    try:
        query = urlencode({'name': name, 'type': 'A'})
        api = API()
        # A macOS Network Extension restart can briefly interrupt forwarding.
        # Retry transport failures within the same eight-second query budget.
        deadline = time.monotonic() + 8
        retries = iter((1, 2) if sys.platform == 'darwin' else ())
        timeout = 8
        while True:
            try:
                reply = api.request('GET', '/dns/query?' + query, timeout=timeout)
                break
            except OSError as exc:
                delay = next(retries, None)
                if delay is None or isinstance(exc, TimeoutError) or time.monotonic() + delay >= deadline:
                    raise
                time.sleep(delay)
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    raise
        addresses = {r['data'] for r in reply.get('Answer') or [] if r.get('type') == 1}
        if reply.get('Status') != 0 or addresses != {expected}:
            failures.append('MagicDNS Mihomo 转发结果与 Tailscale IPv4 不一致')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        detail = type(exc).__name__
        if getattr(exc, 'code', None):
            detail += f' {exc.code}'
        failures.append(f'MagicDNS Mihomo 查询失败（{detail}），请检查 Tailscale 接口绑定')
    if not failures:
        print('MagicDNS: Mihomo 完整域名 OK')
    if (accept and native_dns) or tun:
        checks = [('完整域名', name)]
        if accept and native_dns:
            checks.append(('短名', name.split('.')[0]))
        for label, hostname in checks:
            try:
                if system_addresses(hostname) == {expected}:
                    print(f'MagicDNS: 系统{label} OK')
                    continue
            except (OSError, sp.SubprocessError):
                pass
            failures.append(f'MagicDNS 系统{label}解析失败或地址不匹配')
    if not accept:
        print('MagicDNS: accept-dns=false，跳过系统短名检查')
    elif not native_dns:
        print('MagicDNS: macOS 服务器版未托管系统搜索域，跳过短名检查')
    return failures
