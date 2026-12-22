"""Exercise the shared macOS command and UI backend without changing real login items."""
import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / 'lib'), str(REPO / 'libexec')]
import macos_agents as agents
import macos_management as mgmt
import ollama
from workbench import cli, engine, privilege, registry


class ManagementTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / "WB's prefix"
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.enterContext(patch.object(mgmt, 'DAEMON', self.home / 'daemon'))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_cli_plans_delegate_privileged_and_ordinary_actions(self):
        for target in ('menubar', 'gamepad', 'mihomo', 'tailscale', 'emacs', 'ollama', 'crossdesk'):
            with self.subTest(target=target), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(['--prefix', str(self.root), '--platform', 'macos',
                    'services', 'restart', target, '--json', '--plan']), 0)
                step, = json.loads(output.getvalue())['steps']
                self.assertEqual((step['component'], step['action']), (target, 'restart'))
                self.assertEqual(privilege.needs_admin([step], 'macos'), target in ('mihomo', 'tailscale'))
        for action, args in [('enable', ['mihomo']), ('disable', ['tailscale']), ('start', ['crossdesk']),
                             ('start', []), ('stop', ['emacs', 'ollama']), ('restart', ['--force']),
                             ('status', ['--bogus']), ('list', ['ollama'])]:
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(['--platform', 'macos', 'services', action, *args, '--plan']), 1)
        self.assertFalse(self.root.exists())

    def test_network_guard_applies_to_alias_before_sudo(self):
        with patch.object(cli, 'detect', return_value='macos'), patch('macos_lan.private', return_value=True), \
                patch.object(engine, 'execute') as execute:
            self.assertEqual(cli.main(['--prefix', str(self.root), 'services', 'restart', 'mihomo']), 2)
            execute.assert_not_called()

    def test_only_full_mac_install_offers_setup(self):
        components = registry.discover(REPO, self.root)
        for host, action, args, expected in [('macos', 'install', [], ['offer']), ('macos', 'install', ['base'], []),
                ('macos', 'upgrade', [], []), ('macos', 'check', [], []), ('fedora', 'install', [], [])]:
            steps = cli.workflow(components, action, args, REPO, self.root, host)
            self.assertEqual([s['action'] for s in steps if s['component'] == 'permissions'], expected)
        for target in ('service', 'packages'):
            step = dict(component='emacs', action='install', command=['install', target])
            self.assertFalse(privilege.needs_admin([step], 'macos'))
        self.assertFalse(self.root.exists())

    def test_first_run_needs_local_interactive_install_and_explicit_setup_can_reopen(self):
        app = mgmt.application(self.root)
        app.binary.parent.mkdir(parents=True)
        app.binary.touch()
        (app.app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'WBManagementVersion': 1}))
        marker = self.root / 'data/workbench/management-v1.seen'
        with patch.dict(os.environ, SSH_CONNECTION='', SSH_TTY=''), \
                patch.object(mgmt, 'application', return_value=app), patch.object(app, 'verify'), \
                patch.object(mgmt, 'local_session', return_value=True) as local, \
                patch.object(sys.stdin, 'isatty', return_value=False) as tty, patch.object(sp, 'run') as run:
            self.assertEqual(mgmt.setup(self.root, True), 0)
            run.assert_not_called()
            tty.return_value = True
            self.assertEqual(mgmt.setup(self.root, True), 0)
            self.assertEqual(run.call_args.args[0], ['/usr/bin/open', app.app, '--args', '--setup'])
            marker.parent.mkdir(parents=True)
            marker.touch()
            run.reset_mock()
            mgmt.setup(self.root, True)
            run.assert_not_called()
            mgmt.setup(self.root, False)
            self.assertEqual(run.call_count, 1)
            local.return_value = False
            self.assertEqual(mgmt.setup(self.root, False), 2)
            self.assertEqual(run.call_count, 1)

    def test_check_uses_only_wb_reports_never_prompts_or_restarts(self):
        for name in mgmt.APPS:
            binary = mgmt.APPS[name](self.root).binary
            binary.parent.mkdir(parents=True)
            binary.touch()
        for status, code, pending in [
                ('等待 Xbox 手柄', 'ready', False), ('已暂停', 'ready', False), ('遥控中', 'ready', False),
                ('需要辅助功能权限', 'required', True), ('辅助功能已开启，键鼠事件仍被拒绝', 'blocked', True),
                ('未运行', 'stopped', True), ('映射文件无效', 'invalid', True), ('运行中', 'unknown', True)]:
            def probe(argv):
                self.assertIn(argv[-1], ('--status', '--running'))
                return sp.CompletedProcess(argv, 0, '菜单栏应用：运行中 · ' + status)
            with patch.object(mgmt, 'probe', side_effect=probe), patch.object(sp, 'run') as run, \
                    patch.object(sys, 'platform', 'darwin'), contextlib.redirect_stdout(io.StringIO()) as out:
                result = mgmt.main(self.root, 'permissions', 'check', '--json')
                report = json.loads(out.getvalue())
                self.assertEqual(report['input']['code'], code)
                self.assertEqual(report['pending'], pending)
                self.assertEqual(result, 2 if pending else 0)
                self.assertEqual(set(report['apps']), {'menubar', 'gamepad'})
                run.assert_not_called()

    def test_custom_and_foreign_plists_never_replaced(self):
        for name in agents.LABELS:
            path = agents.agent_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            for spec in (agents.definition(self.home, name), dict(agents.definition(self.root, name), Custom=True)):
                path.write_bytes(plistlib.dumps(spec))
                self.assertEqual(mgmt.login(self.root, name), 'external')
                with self.assertRaises(RuntimeError):
                    agents.set_login(self.root, name, False)
                self.assertEqual(plistlib.loads(path.read_bytes()), spec)
            path.unlink()
            path.symlink_to(self.home / 'elsewhere')
            with self.assertRaises(RuntimeError):
                agents.set_login(self.root, name, True)
            self.assertTrue(path.is_symlink())

    def test_login_switches_idempotent_and_survive_redeployment(self):
        with patch.object(sp, 'run') as run, patch.object(ollama, 'verify'):
            for name in agents.LABELS:
                path = agents.agent_path(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(plistlib.dumps(agents.definition(self.root, name)))
                for enabled in (False, False, True, True):
                    agents.set_login(self.root, name, enabled)
                    self.assertEqual(mgmt.login(self.root, name), 'enabled' if enabled else 'disabled')
                    if name == 'ollama':
                        ollama.apply(self.root, 'macos')
                    spec = agents.deployment(self.root, name, path)
                    self.assertEqual(spec, plistlib.loads(path.read_bytes()))
                    self.assertEqual((spec['KeepAlive'], spec['RunAtLoad']), (enabled, enabled))
            run.assert_not_called()

    def test_background_schedule_and_policy_are_separate_from_access(self):
        path = self.home / 'Library/LaunchAgents/io.workbench.mihomo.subscription.plist'
        path.parent.mkdir(parents=True)
        log = self.root / 'logs/mihomo-subscription.log'
        log.parent.mkdir(parents=True)
        path.write_bytes(plistlib.dumps(dict(Label=path.stem, StandardOutPath=str(log))))
        for exitcode, status in [(0, '等待调度'), (1, '上次失败'), (2, '上次按策略暂停')]:
            log.write_text('secret\n[PENDING] 外网尚未确认，已暂停自动维护。\n')
            result = sp.CompletedProcess([], 0, f'state = not running\n last exit code = {exitcode}')
            with patch.object(mgmt, 'probe', return_value=result):
                self.assertEqual(mgmt.task(self.root, 'subscription'), status)
                self.assertEqual(mgmt.task(self.home, 'subscription'), '其他配置')

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS commands')
    def test_public_json_checks_no_footer_or_writes(self):
        for command, code in [(['permissions', 'check'], 2), (['permissions', 'status'], 0),
                              (['services', 'status', 'gamepad'], 0)]:
            result = sp.run([sys.executable, REPO / 'bin/workbench', '--prefix', self.root, *command, '--json'],
                            capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertIsInstance(json.loads(result.stdout), dict)
        self.assertFalse(self.root.exists())
