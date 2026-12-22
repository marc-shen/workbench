"""Local-only link observation and the shared macOS Mihomo maintenance gate."""
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess as sp
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass

from mihomo_runtime import private_json

SETTLE = 12
BACKOFF = (60, 120, 300)
LABEL = 'io.workbench.mihomo.tailnet'
PRIVATE = '私密传输已开启，已暂停联网维护。退出请运行 wb mihomo lan off'


def read(*cmd):
    return sp.run(cmd, capture_output=True, text=True, check=True, timeout=4).stdout


def digest(value):
    return hashlib.sha256(repr(value).encode()).hexdigest()


@dataclass(frozen=True)
class Links:
    addresses: tuple  # (interface, ip_interface)
    routes: tuple     # (interface, gateway, IP version), main routes first
    portal: bool = False
    association: str = ''

    @property
    def key(self):
        return digest((self.addresses, self.routes, self.portal, self.association))

    def identities(self):
        # Do not expire privacy on a lease renewal, a new secondary interface
        # or a transient loss of the gateway. Require both values to change.
        result = {}
        for dev, gw, version in self.routes:
            for name, addr in self.addresses:
                if name == dev and addr.version == version and not addr.ip.is_link_local:
                    result.setdefault(dev + '/' + str(version), [digest(str(addr.network)), digest(gw)])
        return result


def parse_links(interfaces, tables):
    addresses = []
    for block in re.split(r'(?m)(?=^\S)', interfaces):
        match = re.match(r'(en\d+): flags=\d+<[^>]*\bUP\b', block)
        if not match or 'status: inactive' in block:
            continue
        for addr, mask in re.findall(r'\binet (\S+) netmask (0x[0-9a-fA-F]+)', block):
            prefix = int(mask, 16).bit_count()
            addresses.append((match[1], ipaddress.ip_interface(f'{addr}/{prefix}')))
        for addr, prefix in re.findall(r'\binet6 ([\da-fA-F:]+)(?:%\S+)? prefixlen (\d+)', block):
            addresses.append((match[1], ipaddress.ip_interface(f'{addr}/{prefix}')))
    routes = []
    for version, table in tables:
        for line in table.splitlines():
            fields = line.split()
            if len(fields) < 4 or fields[0] != 'default' or 'G' not in fields[2]:
                continue
            dev, gw = fields[3], fields[1]
            if any(name == dev and addr.version == version and not addr.ip.is_link_local
                   for name, addr in addresses):
                routes.append(('I' in fields[2], (dev, gw, version)))
    routes.sort(key=lambda item: item[0])
    return Links(tuple(sorted(addresses, key=str)), tuple(route for _, route in routes))


def snapshot():
    links = parse_links(read('/sbin/ifconfig', '-a'),
                        [(v, read('/usr/sbin/netstat', '-rn', '-f', family))
                         for v, family in ((4, 'inet'), (6, 'inet6'))])
    if not links.routes:
        return links
    dev = links.routes[0][0]
    commands = [f'show State:/Network/Interface/{dev}/CaptiveNetwork']
    commands.extend(f'show State:/Network/Interface/{name}/AirPort'
                    for name in sorted({name for name, _ in links.addresses}))
    info = sp.run(['/usr/sbin/scutil'], input='\n'.join(commands) + '\n',
                  capture_output=True, text=True, timeout=3, check=True).stdout
    # Distinguish rapid reassociations that reuse the exact same DHCP lease.
    joins = re.findall(r'AutoJoinTimestamp : (.+)', info)
    return Links(links.addresses, links.routes, 'WaitingOnUI : TRUE' in info, digest(joins))


def folder(root):
    return root / 'data/macos-network'


def load(root, name):
    try:
        data = json.loads((folder(root) / name).read_text())
        if not isinstance(data, dict):
            raise ValueError('invalid local network state')
        return data
    except FileNotFoundError:
        return {}


@contextmanager
def state_lock(root):
    path = folder(root)
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (path / '.lan.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def private(root):
    return (folder(root) / 'private.json').exists()


def observe(root, *, wake=False, command=None):
    with state_lock(root):
        links = snapshot()
        previous = load(root, 'link.json')
        now = time.time()
        if command == 'on':
            private_json(folder(root) / 'private.json', {'identities': links.identities()})
        elif command == 'off':
            (folder(root) / 'private.json').unlink(missing_ok=True)
        if wake or command or previous.get('key') != links.key or now < previous.get('since', 0):
            previous = dict(key=links.key, since=now, generation=secrets.token_hex(12))
            private_json(folder(root) / 'link.json', previous)
        return links, previous


def current(root, token):
    return (not private(root) and snapshot().key == token['key']
            and load(root, 'link.json') == token and not private(root))


def changed_network(old, links):
    new = links.identities()
    # One unambiguous physical link only. With multiple links, stay private.
    devices = {key.split('/')[0] for key in old}
    return (len(devices) == 1 and bool(old) and all(
        key in new and old[key][0] != new[key][0] and old[key][1] != new[key][1] for key in old))


def record(root, token, phase, failures=0):
    delay = BACKOFF[min(failures, len(BACKOFF)) - 1] if failures else 0
    private_json(folder(root) / 'health.json', dict(generation=token['generation'], phase=phase,
                 failures=failures, retry=time.time() + delay if delay else 0))


def maintenance(root):
    """Called by the one periodic LaunchAgent. Return a validated generation or pause."""
    links, token = observe(root)
    if time.time() - token['since'] < SETTLE:
        return None
    if private(root):
        with state_lock(root):
            if (load(root, 'link.json') != token or snapshot() != links
                    or not changed_network(load(root, 'private.json').get('identities', {}), links)):
                return None
            (folder(root) / 'private.json').unlink()
    if not links.routes or links.portal:
        return None
    health = load(root, 'health.json')
    if health.get('generation') != token['generation']:
        health = {}
    if health.get('retry', 0) > time.time():
        return None
    if health.get('phase') == 'online':
        return token, False
    from macos_mihomo_recovery import online
    for dev, _, version in links.routes:
        if not current(root, token):
            return None
        if online(dev, version):
            if current(root, token):
                record(root, token, 'online')
                return token, True
            return None
    if current(root, token):
        record(root, token, 'unconfirmed', health.get('failures', 0) + 1)
    return None


def paused(root):
    if private(root):
        return PRIVATE
    token = load(root, 'link.json')
    if not token:
        return None
    health = load(root, 'health.json')
    if (health.get('generation') != token.get('generation') or health.get('phase') != 'online'
            or not current(root, token)):
        return '局域网传输仍可用，外网尚未确认，已暂停自动维护。可用 wb mihomo lan status 查看状态。'


def subscription_pause(root):
    """Give the existing network agent time to validate a newly observed link."""
    reason = paused(root)
    if not reason or private(root):
        return reason
    deadline = time.monotonic() + 30
    requested = False
    print('正在等待物理出口验证，最多等待 30 秒…', flush=True)
    while reason:
        if private(root):
            return PRIVATE
        links, token = observe(root)
        if not links.routes or links.portal or time.monotonic() >= deadline:
            return reason
        health = load(root, 'health.json')
        if health.get('generation') == token['generation'] and health.get('retry', 0) > time.time():
            return reason
        if not requested and time.time() - token['since'] >= SETTLE + 2:
            request_check()
            requested = True
        time.sleep(1)
        reason = paused(root)
    return None


def route_status(links, target):
    ip = ipaddress.ip_address(target)
    candidates = {name for name, addr in links.addresses if ip in addr.network}
    try:
        route = read('/sbin/route', '-n', 'get', '-inet6' if ip.version == 6 else '-inet', str(ip))
    except sp.CalledProcessError:
        return '没有可用路由'
    match = re.search(r'interface:\s+(\S+)', route)
    dev = match[1] if match else '未知'
    if not candidates:
        return f'不在当前直连网段，出口 {dev}，请核实设备身份'
    if dev not in candidates or 'GATEWAY' in route or len(candidates) != 1:
        return f'路由冲突或不明确，实际出口 {dev}，请先核实设备身份'
    return f'本地直连 {dev}（仅核对路由）'


def status(root, target=None):
    links = snapshot()
    token, health = load(root, 'link.json'), load(root, 'health.json')
    tone = 'warn'
    if private(root):
        mode = PRIVATE
    elif links.portal:
        mode = '等待 Wi-Fi 认证，请先完成登录。'
    elif not links.routes:
        mode = '无物理默认出口，暂停外网维护。'
    elif token.get('key') != links.key or health.get('generation') != token.get('generation'):
        mode = '自动模式，等待网络稳定和出口验证。'
    elif health.get('phase') == 'online':
        mode, tone = '自动模式 · 物理出口已通过验证', 'dim'
    else:
        delay = max(0, int(health.get('retry', 0) - time.time()))
        mode = f'自动模式，外网未确认，暂停维护。下次检查约 {delay} 秒后。'
    if target:
        if private(root):
            try:
                ipaddress.ip_address(target)
            except ValueError:
                raise RuntimeError('私密传输期间暂停域名查询，可指定 IP 检查本地路由。') from None
        from macos_route_report import report
        print(report(root, links, target, read, mode=mode, mode_tone=tone))
        return
    from macos_route_view import Flow, Step
    from macos_route_report import physical_network, ports
    flow = Flow()
    flow.step(Step('局域网状态', mode, tone='target' if tone == 'dim' else tone, symbol='◉'))
    flow.step(physical_network(links, ports(read), []))
    for index, (dev, gw, version) in enumerate(links.routes, 1):
        result = route_status(links, gw) if version == 4 else gw
        tone = 'warn' if '冲突' in result or '没有' in result else 'stage'
        flow.step(Step(f'IPv{version} 出口 {dev}', result, tone=tone,
                       symbol='▼' if index == len(links.routes) else '●'))
    print(flow.finish())


def action(root, args):
    command, *extra = args or ['status']
    if len(extra) == 2 and extra[0] == '--target':
        extra = ['--target=' + extra[1]]
    if command not in ('on', 'off', 'status') or len(extra) > int(command == 'status'):
        raise RuntimeError('用法：wb mihomo lan on | off | status [--target=域名或IP]')
    target = None
    if extra:
        if not extra[0].startswith('--target='):
            raise RuntimeError('请用 --target=域名或IP 指定设备')
        from macos_target_dns import normalize
        target = normalize(extra[0].split('=', 1)[1])
    if command != 'status':
        observe(root, command=command)
        sp.run(['/usr/bin/notifyutil', '-p', 'io.workbench.lan.changed'], timeout=3)
    status(root, target)
    return 0


def request_check():
    # kickstart can wait for launchd's throttle even after the job has been
    # scheduled. Never kill the running job or restart the listener over this.
    try:
        sp.run(['/bin/launchctl', 'kickstart', f'gui/{os.getuid()}/{LABEL}'], timeout=2)
    except sp.TimeoutExpired:
        pass  # The scheduled check or the next periodic check will pick it up.


def watch(root):
    """Listen to Darwin network changes. The existing 60 s agent also polls independently."""
    cmd = ['/usr/bin/notifyutil', '-R', '-w', 'com.apple.system.config.network_change',
           '-w', 'io.workbench.lan.changed']
    last = generation = None
    deadline = None
    with sp.Popen(cmd, stdout=sp.PIPE) as listener:
        try:
            while True:
                _, token = observe(root, wake=last is None or time.time() - last > 75)
                last = time.time()
                if token['generation'] != generation:
                    generation = token['generation']
                    deadline = token['since'] + SETTLE + 1
                if deadline and deadline <= last:
                    request_check()
                    deadline = None
                timeout = max(0, min(60, deadline - last)) if deadline else 60
                if select.select([listener.stdout], [], [], timeout)[0]:
                    if not os.read(listener.stdout.fileno(), 4096):
                        raise RuntimeError('network notification listener stopped')
                    time.sleep(0.25)
        finally:
            listener.terminate()


if __name__ == '__main__':
    os.umask(0o077)
    watch(Path(sys.argv[1]).resolve())
