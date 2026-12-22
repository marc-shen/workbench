"""Exercise the macOS-only component without starting an input source."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'lib'))
sys.path.insert(0, str(REPO / 'libexec'))

import gamepad
from workbench import cli, engine, registry, updates
from workbench.privilege import needs_admin
from update_checks import Checker


class GamepadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / 'Test Software'
        self.components = registry.discover(REPO, self.root)

    def test_macos_workflow_only(self):
        for action in ('install', 'upgrade', 'check'):
            steps = cli.workflow(self.components, action, [], REPO, self.root, 'macos')
            matches = [step for step in steps if step['component'] == 'gamepad']
            expected = {'install': ['install', 'check'], 'upgrade': [], 'check': ['check']}
            self.assertEqual([step['action'] for step in matches], expected[action])
            self.assertFalse(needs_admin(matches, 'macos'))
        items = updates.candidates(self.components, 'macos', REPO, 'macos')
        self.assertTrue(next(item for item in items if item['component'] == 'gamepad')['separate'])
        report = {'items': [dict(id='gamepad', status='update')]}
        self.assertFalse(updates.selected_steps(report, items, self.components, REPO, self.root, 'macos'))
        for platform in ('steamdeck', 'ubuntu', 'debian', 'fedora'):
            with self.assertRaisesRegex(RuntimeError, 'not supported'):
                engine.plan(self.components, 'gamepad', 'install', [], REPO, self.root, platform)
        self.assertFalse(self.root.exists())

    def test_login_is_opt_in_and_preserves_other_prefix(self):
        path = self.home / 'Library/LaunchAgents/org.workbench.gamepad.plist'
        with patch.dict(os.environ, HOME=str(self.home)):
            gamepad.login(self.root, 'list')
            self.assertFalse(path.exists())
            gamepad.login(self.root, 'enable')
            gamepad.login(self.root, 'enable')
            data = plistlib.loads(path.read_bytes())
            self.assertTrue(data['RunAtLoad'])
            self.assertNotIn('KeepAlive', data)
            self.assertEqual(data['ProgramArguments'][-1], str(self.root / 'apps/gamepad/current' / gamepad.BUNDLE))
            with self.assertRaises(RuntimeError):
                gamepad.login(self.home / 'other', 'disable')
            self.assertTrue(path.is_file())
            gamepad.login(self.root, 'disable')
            self.assertFalse(path.exists())

    def test_menu_pause_reuses_running_app_and_never_starts_a_stopped_app(self):
        app = gamepad.application(self.root)
        info = app.app / 'Contents/Info.plist'
        info.parent.mkdir(parents=True)
        info.write_bytes(plistlib.dumps({'WBMenuPath': 'test'}))
        with patch.object(gamepad, 'application', return_value=app), patch.object(app, 'verify'), \
                patch.object(app, 'action') as action, patch.object(subprocess, 'run') as run:
            run.return_value.returncode = 1
            with self.assertRaises(RuntimeError):
                gamepad.main(self.root, 'pause')
            action.assert_not_called()
            run.assert_called_once_with([app.binary, '--running'])
            run.return_value.returncode = 0
            for operation, value in [('pause', 'true'), ('resume', 'false')]:
                gamepad.main(self.root, operation)
                run.assert_called_with(['/usr/bin/defaults', 'write', gamepad.LABEL, 'Paused', '-bool', value],
                                       check=True)
                action.assert_called_once_with('restart')
                action.reset_mock()
            gamepad.main(self.root, 'edit')
            run.assert_called_with(['/usr/bin/open', '-b', 'com.apple.TextEdit',
                                    self.root / 'config/gamepad/mapping.json'], check=True)

    @unittest.skipUnless(sys.platform == 'darwin', 'Apple frameworks')
    def test_shortcut_mouse_events(self):
        binary = self.home / 'events'
        subprocess.run(['/usr/bin/clang', '-fobjc-arc', '-framework', 'Cocoa',
                        '-framework', 'Carbon', '-framework', 'GameController',
                        REPO / 'tests/test-gamepad-events.m', '-o', binary], check=True)
        subprocess.run([binary, gamepad.SOURCE / 'mapping.json'], check=True)

    @unittest.skipUnless(sys.platform == 'darwin', 'Apple frameworks')
    def test_synthetic_input(self):
        binary = self.home / 'frames'
        subprocess.run(['/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-Werror',
                        '-framework', 'Cocoa', '-framework', 'CoreGraphics', REPO / 'tests/test-gamepad.m', '-o', binary], check=True)
        subprocess.run([binary, gamepad.SOURCE / 'mapping.json'], check=True)

    @unittest.skipUnless(sys.platform == 'darwin', 'native macOS bundle')
    def test_install_check_update_and_invalid_config_rollback(self):
        def run(action, *args, ok=True):
            result = subprocess.run([sys.executable, REPO / 'bin/workbench', '--prefix', self.root, 'gamepad', action, *args],
                                    env=dict(os.environ, HOME=str(self.home)), capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)

        checker = Checker(REPO, self.root, 'macos', self.components)
        item = dict(component='gamepad', args=[])
        self.assertEqual(checker.check(item)['status'], 'missing')
        run('install')
        run('check')
        self.assertEqual(checker.check(item)['status'], 'current')
        current = self.root / 'apps/gamepad/current'
        binary = current / gamepad.BUNDLE / 'Contents/MacOS/Gamepad'
        config = self.root / 'config/gamepad/mapping.json'
        self.assertFalse((self.home / 'Library/LaunchAgents/org.workbench.gamepad.plist').exists())
        original = binary.stat().st_ino
        mapping = json.loads(config.read_text())
        for power in (True, 'linear', 0.9, 3.1):
            config.write_text(json.dumps(dict(mapping, PointerPower=power)))
            run('check', ok=False)
        for speed in (True, 'fast', 0, 3.1):
            config.write_text(json.dumps(dict(mapping, PointerSpeed=speed)))
            run('check', ok=False)
        config.write_text(json.dumps(dict(mapping, RSB='none')))
        run('install')
        self.assertEqual(binary.stat().st_ino, original)
        receipt = current / 'receipt.json'
        receipt.write_text(json.dumps(dict(component='gamepad', version='old')))
        self.assertEqual(checker.check(item)['status'], 'update')
        config.write_text(json.dumps(dict(mapping, RSB='unknown')))
        run('check', ok=False)
        run('upgrade', ok=False)
        run('upgrade', '--rebuild', ok=False)
        self.assertEqual(binary.stat().st_ino, original)
        self.assertEqual(json.loads(config.read_text())['RSB'], 'unknown')
        config.write_text(json.dumps(dict(mapping, RSB='none')))
        run('install')
        run('upgrade')
        self.assertEqual(binary.stat().st_ino, original)
        self.assertEqual(json.loads(receipt.read_text())['version'], 'old')
        run('install', '--rebuild', ok=False)
        run('upgrade', '--rebuild')
        self.assertNotEqual(binary.stat().st_ino, original)
        self.assertEqual(checker.check(item)['status'], 'current')
        self.assertEqual(json.loads(config.read_text())['RSB'], 'none')
