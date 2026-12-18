"""Runtime checks, including native DNS and Steam container certificate trust."""
import hashlib
import json
from pathlib import Path
import subprocess as sp
import time
from mihomo_runtime import API


def dns_issues():
    if Path('/etc/resolv.conf').resolve() != Path('/run/systemd/resolve/stub-resolv.conf'):
        return ['DNS must use the systemd-resolved stub: workbench mihomo apply']
    return []


def tailscale_issues():
    issues = dns_issues()
    try:
        result = sp.run(['/opt/tailscale/tailscale', 'status', '--json'], capture_output=True, text=True, timeout=8)
        data = json.loads(result.stdout)
        if data.get('BackendState') != 'Running':
            issues.append('Tailscale is not logged in/running')
        for msg in data.get('Health') or []:
            if msg == 'Some peers are advertising routes but --accept-routes is false':
                # Declining optional subnet routes is a valid preference, as
                # on the macOS backend. Keep the notice without blocking updates.
                print('WARNING: Tailscale: ' + msg)
            else:
                issues.append('Tailscale: ' + msg)
    except (OSError, ValueError, sp.TimeoutExpired):
        issues.append('Cannot read Tailscale health')
    return issues


def steam_https(ca, host):
    for attempt in range(3):
        result = sp.run(['curl', '--noproxy', '*', '--cacert', str(ca), '-sS',
            '--connect-timeout', '8', '--max-time', '12', '-o', '/dev/null', 'https://' + host + '/'],
            capture_output=True, timeout=15)
        if result.returncode not in (6, 7, 28, 35, 52, 56) or attempt == 2:
            return result.returncode
        time.sleep(attempt + 1)


def steam_tls_issues():
    bundles = {}
    issues = []
    for process in Path('/proc').iterdir():
        if not process.name.isdigit():
            continue
        try:
            if (process/'comm').read_text().strip() not in ('steam', 'steamwebhelper'):
                continue
            ca = process/'root/etc/ssl/certs/ca-certificates.crt'
            bundles.setdefault(hashlib.sha256(ca.read_bytes()).digest(), ca)
        except OSError:
            pass
    for ca in bundles.values():
        for host in ('login.steampowered.com', 'steamcommunity.com'):
            code = steam_https(ca, host)
            if code:
                issues.append(f'Steam runtime HTTPS failed: {host} (curl {code})')
    return list(dict.fromkeys(issues))


def mihomo_issues(*, check_magicdns=True):
    from mihomo_network import state_path
    issues = dns_issues()
    try:
        config = API().request('GET', '/configs')
        state = json.loads(state_path().read_text())
        tun = Path('/sys/class/net/mihomo-tun').exists()
        if bool(config['tun']['enable']) != tun:
            issues.append('TUN API state disagrees with the actual interface')
        if state['phase'] in ('failed', 'stopped', 'routing-pending'):
            issues.append('Network supervisor: ' + state['phase'])
        if state['phase'] in ('offline', 'portal', 'limited') and tun:
            issues.append('Standby network unexpectedly has an active TUN')
        if state['phase'] in ('online', 'manual'):
            issues.extend(steam_tls_issues())
            if check_magicdns:
                from mihomo_magicdns import issues as magicdns_issues
                issues.extend(magicdns_issues(['/opt/tailscale/tailscale'], tun))
    except (OSError, ValueError, KeyError, sp.TimeoutExpired):
        issues.append('Controller or network supervisor state is unavailable')
    return issues


def controller_ready():
    """A working standby controller is healthy even without a physical network."""
    from mihomo_network import state_path
    config = API().request('GET', '/configs', timeout=2)
    state = json.loads(state_path().read_text())
    phase = state['phase']
    tun = bool(config['tun']['enable'])
    if tun != Path('/sys/class/net/mihomo-tun').exists():
        return False
    if phase in ('offline', 'portal', 'limited') or (
            phase == 'checking' and state['reason'] == 'networkmanager-unavailable'):
        return config['mode'] == 'direct' and not tun
    if phase == 'online':
        return config['mode'] == state['desired']['mode'] and tun == state['desired']['tun']['enable']
    return False


def wait_ready(timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if controller_ready():
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)
    raise RuntimeError('Mihomo controller/routing did not become healthy')
