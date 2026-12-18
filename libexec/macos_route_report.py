"""Explain macOS routes for a literal IP or the system addresses of a hostname."""
from functools import cache
import ipaddress
import json
import re
import subprocess as sp

import macos_tailscale_mode
import mihomo_magicdns
import macos_target_dns as dns
from mihomo_runtime import API
from macos_route_view import Flow, Step

UNAVAILABLE = (OSError, sp.SubprocessError, RuntimeError, ValueError, TypeError)
UNKNOWN = '未知'


def label(value):
    # Names supplied by peers and subscriptions must not contain terminal controls.
    return ''.join(c for c in str(value) if c.isprintable())[:120] or UNKNOWN


def lookup(read, ip):
    try:
        raw = read('/sbin/route', '-n', 'get', '-inet6' if ip.version == 6 else '-inet', str(ip))
    except sp.CalledProcessError as error:
        if 'not in table' in str(error.stderr).lower():
            return {}, '没有匹配路由'
        return {}, '路由查询失败'
    except (OSError, sp.TimeoutExpired):
        return {}, '无法读取路由'
    # Darwin route(8) can return zero with empty stdout for an absent route.
    if not raw.strip():
        return {}, '没有匹配路由'
    fields = dict(re.findall(r'(?m)^\s*([a-z]+):[ \t]*(\S+)', raw))
    mtu = re.search(r'(?m)^\s*recvpipe\b.*\bmtu\b.*\n\s*((?:\d+\s+){6}\d+)', raw)
    if mtu:
        fields['mtu'] = mtu[1].split()[6]
    return fields, '' if fields.get('interface') else '无法确定出口接口'


def prefix(fields, ip):
    dest = fields.get('destination', '')
    mask = fields.get('mask')
    if dest == 'default':
        return '::/0' if ip.version == 6 else '0.0.0.0/0'
    try:
        address = ipaddress.ip_address(dest.split('%')[0])
        if 'HOST' in fields.get('flags', ''):
            return str(ipaddress.ip_network(address))
        if mask:
            bits = int(ipaddress.ip_address(mask))
            length = bits.bit_count()
            if bits == ((1 << length) - 1) << (address.max_prefixlen - length):
                return str(ipaddress.ip_network((address, length), strict=False))
    except ValueError:
        pass
    return dest or UNKNOWN


def matching(routes, ip):
    for item in routes or []:
        try:
            network = ipaddress.ip_network(item, strict=False)
            if ip in network:
                yield network
        except ValueError:
            continue


def ports(read):
    try:
        info = read('/usr/sbin/networksetup', '-listallhardwareports')
    except UNAVAILABLE:
        return {}
    return {dev: name for name, dev in re.findall(r'Hardware Port: (.+)\nDevice: (\S+)', info)}


def tailscale(root, read):
    try:
        state = json.loads(read(*macos_tailscale_mode.command(root), 'status', '--json'))
        if not isinstance(state, dict):
            return {}, None
        if state.get('BackendState') != 'Running':
            return state, None
        return state, mihomo_magicdns.mac_interface(state.get('TailscaleIPs') or [])
    except UNAVAILABLE:
        return {}, None


def peer_route(state, ip):
    matches = []
    for peer in (state.get('Peer') or {}).values():
        if str(ip) in (peer.get('TailscaleIPs') or []):
            return '节点', peer, None
        for net in matching(peer.get('PrimaryRoutes'), ip):
            matches.append((net, peer))
    if matches:
        net, peer = max(matches, key=lambda item: item[0].prefixlen)
        return '子网路由器', peer, net
    exit_id = (state.get('ExitNodeStatus') or {}).get('ID')
    if exit_id:
        for peer in (state.get('Peer') or {}).values():
            if peer.get('ID') == exit_id:
                return '出口节点', peer, None
    return '', {}, None


def peer_info(peer):
    addresses = peer.get('TailscaleIPs') or []
    name = label(peer.get('HostName') or (peer.get('DNSName') or '').split('.')[0])
    online = {True: '在线', False: '离线'}.get(peer.get('Online'), '状态未知')
    return name, '  '.join([name, *addresses[:1], online])


def connections(fetch, ip, domain):
    data = fetch('/connections')
    if data is None:
        return ['无法读取活动连接，未确定最终分流']
    hits = set()
    for conn in (data or {}).get('connections') or []:
        meta = conn.get('metadata') or {}
        # Shared CDN IPs alone cannot identify the requested website.
        if domain and domain.rstrip('.') not in {
                (meta.get(key) or '').lower().rstrip('.') for key in ('host', 'sniffHost')}:
            continue
        try:
            if ipaddress.ip_address(meta.get('destinationIP')) != ip:
                continue
        except ValueError:
            continue
        chain = ' → '.join(label(name) for name in reversed(conn.get('chains') or []))
        rule = ' '.join(label(conn[k]) for k in ('rule', 'rulePayload') if conn.get(k))
        hits.add(f"{label(meta.get('type') or '?')}  {label(meta.get('network') or '?')} "
                 f"{label(meta.get('destinationPort') or '?')}  "
                 f"{rule or '规则未知'}  {chain or '策略未知'}")
    return sorted(hits)[:5] or ['没有匹配的活动连接，无法确定最终分流']


def route_details(links, ip, read, hardware, state, tsdev, config, fetch, domain):
    route, error = lookup(read, ip)
    dev = route.get('interface')
    flags = route.get('flags', '').strip('<>').split(',')
    gateway = route.get('gateway')
    physical = {name for name, _ in links.addresses}
    local = {name for name, addr in links.addresses if ip in addr.network}
    tun = config.get('tun') or {}
    mhdev = tun.get('device') if tun.get('enable') else None
    excluded = max(matching(tun.get('route-exclude-address'), ip), key=lambda n: n.prefixlen, default=None)
    blocked = any(flag in flags for flag in ('REJECT', 'BLACKHOLE'))
    ts = bool(dev and dev == tsdev and not blocked)
    mh = bool(dev and dev == mhdev and not blocked)
    special = str(ip) in ('100.100.100.100', 'fd7a:115c:a1e0::53')
    role, peer, net = peer_route(state, ip) if not special else ('', {}, None)
    name, details = peer_info(peer)
    owner = hardware.get(dev, '物理接口' if dev in physical else '归属未确认')
    if error or blocked:
        path = error or '系统路由拒绝或丢弃此目标'
    elif ts:
        owner = 'Tailscale'
        path = f'Mac → Tailscale ({dev})'
        if special:
            path += ' → MagicDNS'
        elif peer:
            path += f' → {name}'
        if role != '节点':
            path += f' → {ip}'
        else:
            path += f' ({ip})'
    elif mh:
        owner = 'Mihomo TUN'
        path = f'Mac → Mihomo TUN ({dev}) → 由核心分流'
    elif dev == 'lo0':
        owner = '本机回环'
        path = f'Mac → lo0 → {ip}'
    else:
        via = f' → {gateway}' if gateway and 'GATEWAY' in flags else ''
        path = f'Mac → {owner} ({dev}){via} → {ip}'

    steps = []
    rows = []
    if not error:
        rows.append(('命中路由', prefix(route, ip) + (f'    掩码 {route["mask"]}' if route.get('mask') else '')))
        rows.append(('出口接口', f'{dev}  {owner}'))
        rows.append(('下一跳', gateway or ('由隧道处理' if dev.startswith('utun') else '无独立网关')))
        if re.fullmatch(r'utun\d+', dev):
            try:
                info = read('/sbin/ifconfig', dev)
                family = 'inet6' if ip.version == 6 else 'inet'
                addresses = re.findall(rf'(?m)^\s*{family}\s+([\da-fA-F:.]+(?:%\w+)?)', info)
                if addresses:
                    rows.append(('接口地址', '  '.join(addresses)))
            except UNAVAILABLE:
                pass
        if route.get('flags'):
            rows.append(('路由标志', f'{route["flags"]}    MTU {route.get("mtu", UNKNOWN)}', 'dim'))
        if local and dev != 'lo0' and (dev not in local or 'GATEWAY' in flags or len(local) > 1):
            rows.append(('注意', '目标与本地网段重叠，存在路由冲突的可能', 'warn'))
    steps.append(Step('系统路由', rows=tuple(rows)))

    # Only the selected tunnel belongs on the vertical path. A bypass,
    # an overlapping route or a missing controller is a side annotation.
    if not config:
        steps.append(Step('Mihomo', '无法读取本地控制器，未确认 TUN 状态', tone='warn', symbol='├'))
    else:
        status = f'开启 ({mhdev})' if mhdev else '关闭'
        mode = f'{config.get("mode", UNKNOWN)} 模式 · TUN {status}'
        if mh:
            rows = [('活动连接', item) for item in connections(fetch, ip, domain)]
            if excluded:
                rows.insert(0, ('注意', '实际进入 TUN，与排除配置不一致', 'warn'))
            steps.append(Step('Mihomo', mode, tuple(rows), 'active'))
        elif not error and not blocked:
            reason = f'，命中排除网段 {excluded}' if excluded else ''
            steps.append(Step('Mihomo', mode, (('旁路', '未进入 Mihomo TUN' + reason, 'dim'),), 'dim', '├'))
        else:
            steps.append(Step('Mihomo', mode, tone='dim', symbol='├'))

    backend = state.get('BackendState') or '无法读取'
    status = backend + (f' ({tsdev})' if tsdev else '')
    if ts:
        steps.append(Step('Tailscale', status, tone='active'))
        if special:
            steps.append(Step('MagicDNS', 'Tailscale 内置 DNS 地址', tone='dns'))
        elif peer:
            rows = (('子网路由', str(net)),) if net else ()
            steps.append(Step(role, details, rows, 'warn' if peer.get('Online') is False else 'active'))
        else:
            steps.append(Step('节点信息', '已进入 Tailscale，未找到对应的节点信息', tone='warn', symbol='├'))
    else:
        rows = []
        if not tsdev or error or blocked:
            rows.append(('状态', '未确认 Tailscale 转发路径'))
        else:
            rows.append(('旁路', '此目标的系统路由未选择 Tailscale', 'dim'))
            if net:
                rows.append(('覆盖网段', f'{net} 由 {name} 提供，本次未采用', 'dim'))
        # Unused Tailscale routes are decisions at the system routing layer.
        steps.insert(1 if mh else len(steps), Step('Tailscale', status, tuple(rows), 'dim', '├'))
    if error or blocked:
        steps.append(Step('路径中止', path, tone='error', symbol='×'))
    else:
        steps.append(Step('预计路径', path, tone='result', symbol='▼'))
    return tuple(steps)


def physical_network(links, hardware, addresses):
    physical = {name for name, _ in links.addresses}
    rows = []
    if not any(hardware.get(device) in ('Wi-Fi', 'AirPort') for device in physical):
        rows.append(('Wi-Fi', '未识别到有地址的 Wi-Fi 接口', 'dim'))
    for device in sorted(physical):
        rows.append(('网口', f'{hardware.get(device, UNKNOWN)} ({device})', 'strong'))
        for interface, addr in links.addresses:
            if interface == device:
                hit = '  ← 包含目标' if any(ip in addr.network for ip in addresses) else ''
                rows.append((f'IPv{addr.version} 地址', f'{addr.ip}    网段 {addr.network}{hit}'))
        for interface, gw, version in links.routes:
            if interface == device:
                rows.append((f'IPv{version} 网关', gw))
    return Step('本机网络', 'Mac', tuple(rows))


def report(root, links, target, read, *, mode='', mode_tone='dim', console=None):
    # Reuse a single local snapshot for a multi-address DNS response.
    read = cache(read)
    hardware = ports(read)
    state, tsdev = tailscale(root, read)
    api = API()

    @cache
    def fetch(path):
        try:
            return api.request('GET', path, timeout=2)
        except UNAVAILABLE:
            return None

    config = fetch('/configs') or {}
    flow = Flow(console)
    header = (('', mode, mode_tone),) if mode else ()
    domain = None
    try:
        addresses = [ipaddress.ip_address(target)]
    except ValueError:
        domain = target
        flow.step(Step('目标域名', domain, header, 'target', '◉'))
        try:
            resolvers = read('/usr/sbin/scutil', '--dns')
        except UNAVAILABLE:
            resolvers = ''
        try:
            canonical, addresses, elapsed = dns.resolve(domain)
        except RuntimeError as error:
            info = dns.resolver_info(resolvers, domain, '', config.get('tun') or {})
            flow.step(physical_network(links, hardware, []))
            flow.step(Step('系统 DNS 配置', rows=tuple(info), tone='dns'))
            flow.step(Step('解析失败', str(error), tone='error', symbol='×'))
            raise RuntimeError(flow.finish()) from None
        rows = []
        if canonical and canonical.lower().rstrip('.') != domain.rstrip('.'):
            rows.append(('规范名称', label(canonical)))
        for version, kind in ((4, 'A'), (6, 'AAAA')):
            values = [str(ip) for ip in addresses if ip.version == version]
            rows.append((kind, '  '.join(values) or '系统未返回', '' if values else 'dim'))
        flow.step(Step('系统解析', f'{elapsed} ms', tuple(rows), 'dns'))
        info = dns.resolver_info(resolvers, domain, canonical, config.get('tun') or {})
        flow.step(Step('DNS 配置', '候选项，可能命中缓存', tuple(info), 'dim', '├'))
    else:
        flow.step(Step('目标地址', f'{target}  IPv{addresses[0].version}', header, 'target', '◉'))
    flow.step(physical_network(links, hardware, addresses))

    groups = {}
    for ip in addresses:
        detail = route_details(links, ip, read, hardware, state, tsdev, config, fetch, domain)
        groups.setdefault((ip.version, detail), []).append(str(ip))
    for index, ((version, detail), values) in enumerate(groups.items(), 1):
        if len(groups) > 1:
            flow.branch(index, len(groups))
            flow.step(Step(f'路径 {index}/{len(groups)}', f'IPv{version}  ' + ', '.join(values)))
        for step in detail:
            flow.step(step)
    note = '已使用系统解析，未主动连接目标服务。' if domain else '仅查询本机路由和运行状态，未向目标发包。'
    return flow.finish(note + '应用显式设置代理时路径可能不同。')
