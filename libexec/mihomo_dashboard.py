"""DNS compatibility for the pinned MetaCubeXD web dashboard and stock Mihomo."""
import hashlib
import json
from pathlib import Path
import re

from mihomo_runtime import private_json
from mihomo_dns import DISPLAYABLE_NAMESERVERS

REPO = Path(__file__).resolve().parents[1]
MARKER = '/* workbench-dns-v2 */'
UPDATE_HANDLER = ('async function Ue(){me.value||!C.value?.isUpdateAvailable||'
                  'window.confirm(L(`upgradeUIConfirm`))&&'
                  'await x.upgradeUIAPI()&&window.location.reload()}')
MANAGED_UPDATE_HANDLER = ('async function Ue(){window.alert('
    '`此界面由 Workbench 管理。请在终端运行 wb mihomo upgrade ui，'
    '以保留 DNS 显示兼容补丁。`)}')


PREVIOUS_HANDLER = MANAGED_UPDATE_HANDLER.replace('mihomo upgrade ui', 'mihomo update ui')


def patch_update_action(source):
    if source.count(PREVIOUS_HANDLER) == 1:
        return source.replace(PREVIOUS_HANDLER, MANAGED_UPDATE_HANDLER)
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
    # v1.279.1 fixes the upstream editor. Augment only its unsupported-backend
    # branch; keep the Control Agent editor and its validation flow intact.
    fallback = '(E(),i(`p`,at,P(L(n)(`dnsUnavailable`)),1))'
    if source.count(fallback) != 1:
        raise RuntimeError('Unsupported MetaCubeXD DNS bundle; pinned UI changed')
    source = source.replace(fallback, 'f(workbenchDnsPanel,{key:1})')
    # These bindings are from the checksum-pinned release: createElementVNode,
    # ref, watch, useEndpointStore and useRequest (including backend auth).
    return (MARKER + '\nimport{createDnsSnapshotPanel}from "../workbench-dns.js";\n'
            'const workbenchDnsPanel=createDnsSnapshotPanel('
            '{node:c,ref:V,watch:_,endpointStore:v,client:w});\n' + source)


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
                      if any(handler in p.read_text() for handler in (UPDATE_HANDLER, MANAGED_UPDATE_HANDLER, PREVIOUS_HANDLER))]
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
