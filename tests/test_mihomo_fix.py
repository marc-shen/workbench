import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / 'libexec'), str(REPO / 'lib')]
import mihomo_fix as repair
import macos_network as mac
import deck_network as deck
from workbench import builtin, privilege
from workbench.registry import discover, supported

SYSTEMS = ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian')


class FixTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.pointer = self.root / 'apps/metacubexd/current'
        folder = self.root / 'config/mihomo'
        folder.mkdir(parents=True)
        (folder / 'config.yaml').write_text(json.dumps({'external-ui': str(self.pointer),
            'dns': {'enhanced-mode': 'redir-host', 'nameserver': ['172.16.213.102'],
                    'fallback': ['https://1.1.1.1/dns-query#my-proxy']}}))
        for name in ('overrides.yaml', 'provider.yaml', 'subscription.url'):
            (folder / name).write_text('private original ' + name)
        self.original = {p: p.read_bytes() for p in folder.iterdir()}

    def asset(self, name):
        ui = self.pointer.parent / name
        (ui / '_nuxt').mkdir(parents=True)
        for path, value in {
            'index.html': 'managed index', '_nuxt/route.js': 'patched DNS route',
            '_nuxt/update.js': 'managed updater', 'sw.js': 'managed precache',
            'config.js': "const revision = 'abc123';\n// scoped cache migration",
            'workbench-dns.js': 'compatibility module', 'workbench-dns.json': 'saved DNS',
        }.items():
            (ui / path).write_text(value)
        return ui

    def assert_config_unchanged(self):
        for path, content in self.original.items():
            self.assertEqual(path.read_bytes(), content)

    def test_overwritten_or_missing_asset_is_restored_without_touching_config(self):
        for index, path in enumerate(('index.html', '_nuxt/route.js', '_nuxt/update.js',
                                      'workbench-dns.js', 'workbench-dns.json', 'sw.js', 'config.js')):
            with self.subTest(path=path):
                old = self.asset('old-' + str(index))
                new = self.asset('candidate-' + str(index))
                self.pointer.unlink(missing_ok=True)
                self.pointer.symlink_to(old)
                (old / path).unlink()
                with patch.object(repair, 'prepare_asset', return_value=(new, 'test')):
                    repair.fix_dashboard(self.root, 'macos')
                self.assertEqual(self.pointer.resolve(), new)
                self.assertTrue(old.exists())
                self.assertTrue((new / path).exists())
                self.assertNotEqual((new / 'config.js').read_text(), (self.asset('reference-' + str(index)) / 'config.js').read_text())
                self.assert_config_unchanged()

    def test_repeated_fix_keeps_healthy_install_but_refreshes_cache_epoch(self):
        old = self.asset('healthy')
        self.pointer.symlink_to(old)
        previous = (old / 'config.js').read_text()
        for index in range(2):
            candidate = self.asset('candidate-' + str(index))
            with patch.object(repair, 'prepare_asset', return_value=(candidate, 'test')):
                repair.fix_dashboard(self.root, 'steamdeck')
            self.assertEqual(self.pointer.resolve(), old)
            self.assertFalse(candidate.exists())
            current = (old / 'config.js').read_text()
            self.assertNotEqual(current, previous)
            previous = current
        self.assert_config_unchanged()

    def test_unreadable_installed_assets_are_replaced_without_writing_to_old_dir(self):
        old = self.asset('root-owned')
        new = self.asset('candidate')
        self.pointer.symlink_to(old)
        read = Path.read_bytes
        def read_bytes(path):
            if path == self.pointer / 'index.html':
                raise PermissionError('root-owned asset')
            return read(path)
        with patch.object(Path, 'read_bytes', read_bytes), \
                patch.object(repair, 'prepare_asset', return_value=(new, 'test')):
            repair.fix_dashboard(self.root, 'macos')
        self.assertEqual(self.pointer.resolve(), new)
        self.assertEqual((old / 'index.html').read_text(), 'managed index')

    def test_failed_verification_preserves_current_ui_and_config(self):
        old = self.asset('old')
        self.pointer.symlink_to(old)
        with patch.object(repair, 'prepare_asset', side_effect=RuntimeError('SHA256 mismatch')):
            with self.assertRaisesRegex(RuntimeError, 'SHA256 mismatch'):
                repair.fix_dashboard(self.root, 'macos')
        self.assertEqual(self.pointer.resolve(), old)
        self.assertEqual((old / 'config.js').read_text(), "const revision = 'abc123';\n// scoped cache migration")
        self.assert_config_unchanged()

    def test_public_dispatch_and_platform_handlers(self):
        spec = discover(REPO, self.root)['mihomo']
        for system in SYSTEMS:
            self.assertTrue(supported(spec, 'fix', system))
            self.assertTrue(supported(spec, 'update', system))
            with patch.object(builtin, 'detect', return_value=system), \
                    patch.object(builtin, 'backend', return_value=0) as backend:
                self.assertEqual(builtin.main('mihomo', ['fix']), 0)
                backend.assert_called_once_with('mihomo_fix.py', '--prefix', builtin.ROOT, '--system', system)
        with patch.object(repair, 'fix_dashboard') as fix, patch('mihomo_deck.ensure_yaml', return_value=True):
            deck.dispatch(self.root, 'mihomo', 'fix')
            fix.assert_called_once_with(self.root, 'steamdeck')
        with patch.object(repair, 'fix_dashboard') as fix, patch.object(mac, 'ensure_yaml', return_value=True), \
                patch.object(mac.platform, 'system', return_value='Darwin'), \
                patch.object(sys, 'argv', ['macos_network.py', '--prefix', str(self.root), 'mihomo', 'fix']):
            self.assertEqual(mac.main(), 0)
            fix.assert_called_once_with(self.root, 'macos')

    def test_shared_cli_repairs_every_platform_without_changing_config_or_service(self):
        for system in SYSTEMS:
            with self.subTest(system=system):
                old = self.asset('old-' + system)
                (old / 'workbench-dns.js').unlink()
                candidate = self.asset('new-' + system)
                self.pointer.unlink(missing_ok=True)
                self.pointer.symlink_to(old)
                with patch.object(repair, 'prepare_asset', return_value=(candidate, 'test')), \
                        patch.object(subprocess, 'run') as run, \
                        patch.object(os, 'umask'), \
                        patch.object(sys, 'argv', ['mihomo_fix.py', '--prefix', str(self.root), '--system', system]):
                    self.assertEqual(repair.main(), 0)
                self.assertEqual(self.pointer.resolve(), candidate)
                self.assertTrue(old.exists())
                self.assert_config_unchanged()
                run.assert_not_called()

    def test_unmanaged_dashboard_is_rejected_before_downloading(self):
        path = self.root / 'config/mihomo/config.yaml'
        path.write_text(json.dumps({'external-ui': '/custom/ui'}))
        with patch.object(repair, 'prepare_asset') as prepare:
            with self.assertRaisesRegex(RuntimeError, 'external-ui'):
                repair.fix_dashboard(self.root, 'fedora')
        prepare.assert_not_called()

    def test_fix_plan_has_no_install_dependencies_or_admin_prompt(self):
        result = subprocess.run([sys.executable, REPO / 'bin/workbench', 'mihomo', 'fix', '--plan', '--json'],
            env=dict(os.environ, SOFTWARE_HOME=str(self.root)), capture_output=True, text=True, check=True)
        steps = json.loads(result.stdout)['steps']
        self.assertEqual([(s['component'], s['action']) for s in steps], [('mihomo', 'fix')])
        self.assertFalse(privilege.needs_admin(steps))
        result = subprocess.run([sys.executable, REPO / 'bin/workbench', '--complete', 'actions', 'mihomo'],
            capture_output=True, text=True, check=True)
        self.assertIn('fix', result.stdout.splitlines())
