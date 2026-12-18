"""Bounded macOS system lookup and read-only resolver configuration summary."""
import ipaddress
import json
import re
import socket
import subprocess as sp
import sys
import time


def normalize(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        try:
            ascii_name = value.encode('idna').decode('ascii').lower()
        except UnicodeError:
            raise RuntimeError('域名格式无效。') from None
        host = ascii_name.removesuffix('.')
        if (len(host) > 253 or re.fullmatch(r'[\d.]+', host)
                or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part)
                           for part in host.split('.'))):
            raise RuntimeError('--target 需要域名或 IP 地址，请去掉协议、端口和路径。')
        return ascii_name
    if ip.version == 6 and ip.scope_id and not re.fullmatch(r'[a-zA-Z0-9_.-]+', ip.scope_id):
        raise RuntimeError('IPv6 接口名无效。')
    return str(ip)


def system_lookup(name):
    # getaddrinfo uses macOS split DNS, Bonjour, hosts and the system cache.
    start = time.monotonic()
    rows = socket.getaddrinfo(name, None, type=socket.SOCK_STREAM, flags=socket.AI_CANONNAME)
    elapsed = round((time.monotonic() - start) * 1000, 1)
    addresses, canonical = [], ''
    for family, _, _, alias, addr in rows:
        canonical = canonical or alias
        value = addr[0]
        if family == socket.AF_INET6 and addr[3] and '%' not in value:
            value += '%' + socket.if_indextoname(addr[3])
        if value not in addresses:
            addresses.append(value)
    return canonical, addresses, elapsed


def resolve(name):
    try:
        # A separate process allows cancelling a blocked native resolver call.
        result = sp.run([sys.executable, '-I', __file__, name], capture_output=True, text=True, timeout=6)
        if result.returncode:
            raise RuntimeError('系统未能解析该域名，请检查拼写、DNS 分域和当前网络。')
        canonical, values, elapsed = json.loads(result.stdout)
        addresses = [ipaddress.ip_address(value) for value in values]
    except sp.TimeoutExpired:
        raise RuntimeError('系统解析超时（6 秒），未改用其他 DNS。') from None
    if not addresses:
        raise RuntimeError('系统没有返回可用的 IPv4 或 IPv6 地址。')
    return canonical, addresses, elapsed


def resolver_info(text, name, canonical, tun):
    """Describe configured candidates only. getaddrinfo has no responding-server field."""
    host = name.lower().rstrip('.')
    if host == 'localhost':
        return [('本机名称', 'localhost，通常通过本机解析')]
    candidates = {host, canonical.lower().rstrip('.')} if '.' not in host else {host}
    matches, searches = [], []
    for block in re.split(r'(?m)^resolver #\d+\s*$', text.split('DNS configuration (for scoped queries)')[0])[1:]:
        suffix = re.search(r'(?m)^\s*domain\s*:\s*(\S+)', block)
        domain = suffix[1].rstrip('.').lower() if suffix else ''
        search = re.findall(r'search domain\[\d+\]\s*:\s*(\S+)', block)
        searches.extend(search)
        if domain and not any(s == domain or s.endswith('.' + domain) for s in candidates):
            continue
        servers = re.findall(r'nameserver\[\d+\]\s*:\s*(\S+)', block)
        interface = re.search(r'if_index\s*:\s*\d+\s*\((\w+)\)', block)
        order = re.search(r'order\s*:\s*(\d+)', block)
        tags = []
        if interface:
            tags.append(interface[1])
        if re.search(r'options\s*:\s*mdns\b', block):
            tags.append('Bonjour / mDNS')
        if '100.100.100.100' in servers or 'fd7a:115c:a1e0::53' in servers:
            tags.append('Tailscale MagicDNS')
        if tun.get('enable'):
            for prefix in (tun.get('inet4-address') or []) + (tun.get('inet6-address') or []):
                try:
                    if any(ipaddress.ip_address(s) in ipaddress.ip_network(prefix, strict=False) for s in servers):
                        tags.append('Mihomo TUN ' + tun.get('device', ''))
                        break
                except ValueError:
                    continue
        detail = '  '.join(servers + tags)
        if detail:
            kind = '分域配置' if domain else ('搜索候选' if search else '默认候选')
            matches.append((len(domain), int(order[1]) if order else 999999, domain, kind, detail))
    lines = []
    if '.' not in host and searches:
        lines.append(('搜索域', '  '.join(dict.fromkeys(searches))))
    if matches:
        longest = max(m[0] for m in matches)
        for size, _, domain, kind, detail in sorted(matches):
            if size == longest:
                lines.append((kind, (domain + ' → ' if domain else '') + detail))
    if not lines:
        lines.append(('DNS 配置', '未找到匹配的系统 DNS 配置', 'warn'))
    return lines


if __name__ == '__main__':
    try:
        print(json.dumps(system_lookup(sys.argv[1])))
    except OSError:
        sys.exit(1)
