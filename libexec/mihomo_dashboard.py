"""DNS compatibility for the pinned MetaCubeXD web dashboard and stock Mihomo."""
import hashlib
import json
from pathlib import Path
import re

from mihomo_runtime import private_json
from mihomo_dns import DISPLAYABLE_NAMESERVERS

REPO = Path(__file__).resolve().parents[1]
MARKER = '/* workbench-dns-v1 */'
UPDATE_HANDLER = ('async function Ge(){ge.value||!y.value?.isUpdateAvailable||'
                  'window.confirm(F(`upgradeUIConfirm`))&&'
                  '(await v.upgradeUIAPI(),window.location.reload())}')
MANAGED_UPDATE_HANDLER = ('async function Ge(){window.alert('
    '`此界面由 Workbench 管理。请在终端运行 wb mihomo update ui，'
    '以保留 DNS 显示兼容补丁。`)}')


def patch_update_action(source):
    if source.count(MANAGED_UPDATE_HANDLER) == 1:
        return source
    if source.count(UPDATE_HANDLER) != 1:
        raise RuntimeError('Unsupported MetaCubeXD dashboard update action')
    return source.replace(UPDATE_HANDLER, MANAGED_UPDATE_HANDLER)


def publish_dns(root, config, ui=None):
    """Publish saved mode and known resolvers, never credentials or private URLs."""
    ui = Path(ui) if ui is not None else Path(root) / 'apps/metacubexd/current'
    if not (ui / 'index.html').exists():
        return
    dns = config.get('dns', {})
    resolvers = dns.get('nameserver', [])
    visible = [server for server in resolvers if server in DISPLAYABLE_NAMESERVERS]
    private_json(ui / 'workbench-dns.json', {
        'schema': 1, 'source': 'saved-config',
        'dns': {'enable': dns.get('enable', False),
                'enhanced-mode': dns.get('enhanced-mode', 'redir-host'),
                'nameserver': visible, 'nameserver-hidden-count': len(resolvers) - len(visible)},
    })


def patch_bundle(source):
    if MARKER in source:
        return source
    start = source.index('function Je(e){')
    end = source.index('const Ye=', start)
    source = source[:start] + (
        'function Je(e){let{t:n}=I();return workbenchDnsSettings('
        '{reactive:t,ref:C,onDispose:_e,client:se,notify:M,translate:n,mutate:e.mutate})}'
    ) + source[end:]
    replacements = {
        'Fe=[`fake-ip`,`redir-host`]': 'Fe=[`unknown`,`fake-ip`,`redir-host`]',
        'E(k(n)(`dnsSettingsNote`))': 'E(k(H).note.value)',
        'loading:k(H).saving.value,onClick:':
            'disabled:!k(H).editable.value,loading:k(H).saving.value,onClick:',
        '},8,[`loading`])])],2)),k(U)': '},8,[`loading`,`disabled`])])],2)),k(U)',
        '],512),[[S,k(H).form.enhancedMode]]': '],528),[[S,k(H).form.enhancedMode]]',
        '},null,512),[[N,k(H).form.fakeIpRange]]': '},null,528),[[N,k(H).form.fakeIpRange]]',
        '},null,512),[[D,k(H).form.useHosts]]': '},null,528),[[D,k(H).form.useHosts]]',
    }
    for field in ('enhanced-mode', 'fake-ip-range', 'nameserver', 'fallback', 'use-hosts'):
        replacements[f'id:`dns-{field}`,'] = f'id:`dns-{field}`,disabled:!k(H).editable.value,'
    # These two textarea nodes use Vue's explicit dynamic-prop list.
    replacements['ai=[`placeholder`]'] = 'ai=[`placeholder`,`disabled`]'
    replacements['ci=[`placeholder`]'] = 'ci=[`placeholder`,`disabled`]'
    for before, after in replacements.items():
        if source.count(before) != 1:
            raise RuntimeError('Unsupported MetaCubeXD DNS bundle; pinned UI changed')
        source = source.replace(before, after)
    return (MARKER + '\nimport{createDnsSettings as workbenchDnsSettings}'
            'from "../workbench-dns.js";\n' + source)


def install(root, ui=None, *, backup=True):
    """Patch only the pinned settings component; preserve its original for rollback."""
    root = Path(root)
    ui = Path(ui) if ui is not None else root / 'apps/metacubexd/current'
    matches = [p for p in (ui / '_nuxt').glob('*.js')
               if not p.name.startswith('workbench-config-') and 'id:`dns-enhanced-mode`' in p.read_text()]
    if len(matches) != 1:
        raise RuntimeError('Cannot identify MetaCubeXD DNS settings bundle')
    bundle = matches[0]
    original = bundle.read_text()
    patched = re.sub(r'workbench-dns.js\?v=[a-f0-9]+', 'workbench-dns.js', patch_bundle(original))
    module = (REPO / 'config/mihomo/workbench-dns.js').read_text()
    digest = hashlib.sha256((patched + module).encode()).hexdigest()[:16]
    patched = patched.replace('"../workbench-dns.js"', f'"../workbench-dns.js?v={digest}"')
    versioned_bundle = bundle.with_name(f'workbench-config-{digest}.js')
    entries = [p for p in (ui / '_nuxt').glob('*.js') if 'path:`/config`,component:' in p.read_text()]
    if len(entries) != 1:
        raise RuntimeError('Cannot identify MetaCubeXD router entry')
    entry = entries[0]
    update_bundles = [p for p in (ui / '_nuxt').glob('*.js')
                      if UPDATE_HANDLER in p.read_text() or MANAGED_UPDATE_HANDLER in p.read_text()]
    if len(update_bundles) != 1:
        raise RuntimeError('Cannot identify MetaCubeXD dashboard update action')
    update_bundle = update_bundles[0]
    update_patched = patch_update_action(update_bundle.read_text())
    update_digest = hashlib.sha256(update_patched.encode()).hexdigest()[:16]
    entry_updated, count = re.subn(
        re.escape(bundle.name) + r'|workbench-config-[a-f0-9]+\.js', versioned_bundle.name, entry.read_text())
    if count != 2:
        raise RuntimeError('Cannot update MetaCubeXD route import and preload')
    entry_digest = hashlib.sha256(entry_updated.encode()).hexdigest()[:16]
    worker = ui / 'sw.js'
    worker_source = worker.read_text()
    pattern = r'(url:`_nuxt/' + re.escape(bundle.name) + r'`,revision:)(?:null|`[^`]*`)'
    worker_updated, count = re.subn(pattern, lambda m: m[1] + f'`{digest}`', worker_source)
    if count != 1:
        raise RuntimeError('Cannot update MetaCubeXD offline cache revision')
    pattern = r'(url:`_nuxt/' + re.escape(entry.name) + r'`,revision:)(?:null|`[^`]*`)'
    worker_updated, count = re.subn(pattern, lambda m: m[1] + f'`{entry_digest}`', worker_updated)
    if count != 1:
        raise RuntimeError('Cannot update MetaCubeXD entry cache revision')
    pattern = r'(url:`_nuxt/' + re.escape(update_bundle.name) + r'`,revision:)(?:null|`[^`]*`)'
    worker_updated, count = re.subn(pattern, lambda m: m[1] + f'`{update_digest}`', worker_updated)
    if count != 1:
        raise RuntimeError('Cannot update MetaCubeXD update-action cache revision')
    bootstrap = (REPO / 'config/mihomo/dashboard-bootstrap.js').read_text()
    revision = hashlib.sha256((patched + entry_updated + update_patched + bootstrap).encode()).hexdigest()[:16]
    bootstrap = bootstrap.replace('__WORKBENCH_REVISION__', revision)
    if backup:
        backup_dir = root / 'data/metacubexd-dns-backup' / ui.resolve().name
        backup_dir.mkdir(parents=True, exist_ok=True)
        for path in (bundle, entry, update_bundle, worker, ui / 'config.js'):
            target = backup_dir / path.name
            if path.exists() and not target.exists():
                target.write_bytes(path.read_bytes())
    from deck_network import write
    write(ui / 'workbench-dns.js', module)
    write(bundle, patched)
    write(versioned_bundle, patched)
    write(entry, entry_updated)
    write(update_bundle, update_patched)
    write(worker, worker_updated)
    write(ui / 'config.js', bootstrap)
