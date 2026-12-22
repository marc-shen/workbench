"""Keep the native menu connected to supported actions without touching live services."""
import json
import os
import plistlib
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'lib'))
sys.path.insert(0, str(REPO / 'libexec'))
import menubar
import macos_management as management
from workbench import cli, engine, registry, updates
from update_checks import Checker


class MenuTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "WB user's space"
        self.components = registry.discover(REPO, self.root)

    def test_profile_only_installs_and_checks(self):
        for host in ('macos', 'steamdeck', 'ubuntu', 'fedora', 'debian'):
            plan = cli.workflow(self.components, 'install', [], REPO, self.root, host)
            ops = [step['action'] for step in plan if step['component'] == 'menubar']
            self.assertEqual(ops, ['install', 'check'] if host == 'macos' else [])
        self.assertIn('menubar', [item['component'] for item in
                                   updates.candidates(self.components, 'macos', REPO, 'macos')])
        self.assertFalse(self.root.exists())

    def test_dispatch_uses_wb_with_no_mode_or_settings(self):
        with patch('menubar.sp.run', return_value=sp.CompletedProcess([], 0)) as run, \
             patch('macos_tailscale_mode.mode', return_value='personal'):
            for action in menubar.CONTROLS:
                for key in registry.targets(self.components['services'], action, REPO):
                    self.assertIn(action, self.components[key]['actions'])
                    menubar.run_action(self.root, key, action)
                    argv = run.call_args.args[0]
                    if key == 'mihomo':
                        self.assertEqual(argv[:3], ['/usr/bin/open', '-a', 'Terminal'])
                        self.assertTrue(argv[-1].endswith(f'mihomo-{action}.command'))
                    else:
                        self.assertEqual(argv, [*menubar.wb(self.root), 'services', action, key])
            for key in ('tailscale', 'mihomo', 'gamepad'):
                menubar.run_action(self.root, key, 'open')
                self.assertEqual(run.call_args.args[0], [*menubar.wb(self.root), 'services', 'open', key])
            for pair in [('tailscale', 'set'), ('mihomo', 'apply'), ('other', 'start')]:
                with self.assertRaises(ValueError):
                    menubar.run_action(self.root, *pair)
        with patch('macos_tailscale_mode.mode', return_value='server'):
            self.assertTrue(menubar.terminal(self.root, 'tailscale', 'restart'))

    def test_partial_failure_does_not_hide_other_states(self):
        def fake(root, name):
            if name == 'tailscale':
                raise sp.TimeoutExpired('probe', 4)
            return '运行中'
        with patch('macos_management.state', side_effect=fake):
            status = menubar.snapshot(self.root)
        self.assertEqual(status['tailscale'], '状态未知')
        self.assertEqual(status['emacs'], '运行中')
        with patch('macos_management.probe', return_value=sp.CompletedProcess([], 0, '  state = running\n')):
            self.assertEqual(management.job('test'), '运行中')

    def test_gamepad_submenu_dispatch_is_scoped_to_gamepad(self):
        for action in ('pause', 'resume', 'edit'):
            self.assertIn(action, self.components['gamepad']['actions'])
            self.assertEqual(menubar.command(self.root, 'gamepad', action),
                             [*menubar.wb(self.root), 'gamepad', action])
            with self.assertRaises(ValueError):
                menubar.command(self.root, 'mihomo', action)

    def test_permission_recovery_rechecks_state_under_lock(self):
        import gamepad
        app = gamepad.application(self.root)
        info = app.app / 'Contents/Info.plist'
        info.parent.mkdir(parents=True)
        info.write_bytes(plistlib.dumps({'WBMenuPath': str(menubar.application(self.root).app)}))
        with patch('gamepad.application', return_value=app), patch.object(app, 'action') as action:
            for state in ('未运行', '等待 Xbox 手柄', '需要辅助功能权限', '遥控中', '已暂停', '状态未知'):
                with patch('menubar.state', return_value=state):
                    menubar.recover_gamepad(self.root)
            action.assert_not_called()
            with patch('menubar.state', return_value='辅助功能已开启，键鼠事件仍被拒绝'):
                with engine.lock(self.root), patch('builtins.print') as output:
                    menubar.recover_gamepad(self.root)
                    output.assert_called_once_with('deferred')
                    action.assert_not_called()
                menubar.recover_gamepad(self.root)
            action.assert_called_once_with('restart')

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS app')
    def test_install_snapshot_and_login(self):
        app = menubar.application(self.root)
        checker = Checker(REPO, self.root, 'macos', self.components)
        item = dict(component='menubar', args=[])
        self.assertEqual(checker.check(item)['status'], 'missing')
        with patch.dict(os.environ, HOME=str(self.home)):
            menubar.main(self.root, 'install')
            menubar.main(self.root, 'check')
            self.assertEqual(checker.check(item)['status'], 'current')
            with patch('macos_management.state', return_value='未安装'):
                menubar.main(self.root, 'snapshot')
            original = app.binary.stat().st_ino
            menubar.main(self.root, 'install')
            self.assertEqual(app.binary.stat().st_ino, original)
            script = app.app / 'Contents/Resources/mihomo-restart.command'
            self.assertEqual(shlex.split(script.read_text().splitlines()[1]),
                             ['exec', *menubar.wb(self.root), 'services', 'restart', 'mihomo'])
            other = menubar.application(self.root)
            self.assertFalse(other.agent.exists())
            menubar.main(self.root, 'enable')
            self.assertTrue(other.agent.exists())
            menubar.main(self.root, 'disable')
            self.assertFalse(other.agent.exists())

    @unittest.skipUnless(sys.platform == 'darwin', 'AppKit')
    def test_menu_repeated_render_and_controls(self):
        binary = self.home / 'render'
        sp.run(['/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-Werror',
                '-framework', 'Cocoa', REPO / 'tests/test-menubar.m', '-o', binary], check=True)
        sp.run([binary], check=True, timeout=10)
