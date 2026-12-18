import json
import hashlib
import os
from pathlib import Path
import sys
import shutil
import subprocess
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
from mihomo_dashboard import publish_dns, patch_update_action, UPDATE_HANDLER


class DashboardTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed to execute the dashboard handler')
    def test_dashboard_update_preserves_managed_assets(self):
        patched = patch_update_action(UPDATE_HANDLER)
        self.assertEqual(patch_update_action(patched), patched)
        self.assertEqual(patch_update_action(patched.replace('upgrade ui', 'update ui')), patched)
        # Executing the click handler must show the managed command without calling
        # the core's destructive UI updater, confirming an upgrade, or reloading.
        subprocess.run(['node', '--input-type=module', '-e', '''
import assert from 'node:assert/strict';
let notice;
globalThis.window = {alert: value => { notice = value; }};
''' + patched + '''
await Ue();
assert.match(notice, /wb mihomo upgrade ui/);
assert.match(notice, /DNS/);
'''], check=True)

    def test_unknown_dashboard_update_action_fails_closed(self):
        with self.assertRaises(RuntimeError):
            patch_update_action('async function changed(){}')

    def test_snapshot_excludes_secrets_and_tracks_mode_and_known_resolvers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ui = root / 'apps/metacubexd/current'
            ui.mkdir(parents=True)
            (ui / 'index.html').touch()
            config = {'secret': 'controller-secret', 'proxies': [{'password': 'node-secret'}],
                      'dns': {'enable': True, 'enhanced-mode': 'redir-host',
                              'nameserver': ['https://secret@dns.example/query?token=private',
                                             'https://cloudflare-dns.com/dns-query', '172.16.213.102']}}
            publish_dns(root, config)
            path = ui / 'workbench-dns.json'
            self.assertEqual(json.loads(path.read_text()), {'schema': 1, 'source': 'saved-config',
                'dns': {'enable': True, 'enhanced-mode': 'redir-host',
                        'nameserver':['https://cloudflare-dns.com/dns-query','172.16.213.102'],
                        'nameserver-hidden-count':1}})
            config['dns']['enhanced-mode'] = 'fake-ip'
            publish_dns(root, config)
            self.assertEqual(json.loads(path.read_text())['dns']['enhanced-mode'], 'fake-ip')
            publish_dns(root, {'dns': {'enable': False}})
            self.assertFalse(json.loads(path.read_text())['dns']['enable'])

    def test_no_dashboard_does_not_create_public_files(self):
        with tempfile.TemporaryDirectory() as directory:
            publish_dns(Path(directory), {'dns': {'enable': True}})
            self.assertEqual(list(Path(directory).iterdir()), [])


@unittest.skipUnless(os.environ.get('METACUBEXD_ARCHIVE'), 'Set METACUBEXD_ARCHIVE to test the official release')
class DashboardReleaseTests(unittest.TestCase):
    def test_official_release_staging_and_reinstall(self):
        from unittest.mock import patch
        from mihomo_dashboard import install, MARKER
        from mihomo_updates import asset_spec, prepare_asset
        archive = Path(os.environ['METACUBEXD_ARCHIVE'])
        spec = asset_spec('ui', 'macos')
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), spec['sha256'])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'config/mihomo'
            folder.mkdir(parents=True)
            (folder / 'config.yaml').write_text('dns:\n  enable: true\n  enhanced-mode: redir-host\n')
            with patch('mihomo_updates.archive', return_value=archive):
                candidate, version = prepare_asset(root, 'ui', 'macos')
            self.assertEqual(version, spec['version'])
            snapshot = json.loads((candidate / 'workbench-dns.json').read_text())
            self.assertEqual(snapshot['dns']['enhanced-mode'], 'redir-host')
            bundles = list((candidate / '_nuxt').glob('workbench-config-*.js'))
            self.assertEqual(len(bundles), 1)
            self.assertIn(MARKER, bundles[0].read_text())
            before = {p.relative_to(candidate): p.read_bytes() for p in candidate.rglob('*') if p.is_file()}
            install(root, ui=candidate, backup=False)
            self.assertEqual(before, {p.relative_to(candidate): p.read_bytes()
                                     for p in candidate.rglob('*') if p.is_file()})
