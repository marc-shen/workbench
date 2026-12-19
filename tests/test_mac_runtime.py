"""No tests in this module signal real processes or query the user's LaunchAgents."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'libexec'))
sys.path.insert(0, str(REPO / 'lib'))
import crossdesk
import mac_runtime as mac
import ollama
from workbench import engine


class MacRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_launchd_only_controls_the_expected_program(self):
        with patch.object(sp, 'run') as command:
            command.return_value = sp.CompletedProcess([], 0, '  program = /other/app\n  pid = 12\n', '')
            with self.assertRaises(RuntimeError):
                mac.job_pid('app', '/my/app')
            self.assertEqual(mac.job_pid('app', '/other/app'), 12)
            command.return_value = sp.CompletedProcess([], 113, '', 'Could not find service')
            self.assertIsNone(mac.job_pid('app', '/my/app'))

    def test_mapped_file_uses_inode_and_ignores_libraries(self):
        data = 'p12\nftxt\ni123\nn/Apps/My App\nftxt\ni456\nn/usr/lib/dyld\n'
        with patch.object(sp, 'run', return_value=sp.CompletedProcess([], 0, data, '')):
            self.assertEqual(mac.mapped_binary(12), (Path('/Apps/My App'), 123))
            with self.assertRaises(RuntimeError):
                mac.mapped_binary(13)

    def test_socket_guard_rejects_unknown_connections_and_transfers(self):
        listener = 'p12\nf1\nPTCP\nn127.0.0.1:11434\nTST=LISTEN\n'
        signal = 'f2\nPTCP\nnlocal:100->server:9099\nTST=ESTABLISHED\n'
        with patch.object(mac, 'inspect') as read:
            read.return_value = listener
            self.assertTrue(mac.idle_sockets(12, listener=ollama.HOST))
            self.assertFalse(mac.idle_sockets(12, listener='other:11434'))
            read.return_value = listener + 'TQR=1\n'
            self.assertFalse(mac.idle_sockets(12, signaling_port=9099))
            read.return_value = listener + signal
            self.assertTrue(mac.idle_sockets(12, signaling_port=9099))
            self.assertFalse(mac.idle_sockets(12, listener=ollama.HOST))
            for extra in [signal, 'f3\nPUDP\nn*:8000\n', signal.replace('9099', '443')]:
                read.return_value = listener + signal + extra
                self.assertFalse(mac.idle_sockets(12, signaling_port=9099))
            read.side_effect = RuntimeError()
            self.assertFalse(mac.idle_sockets(12))

    def test_quit_wait_for_exit_then_reopen_and_verify(self):
        quit_app, ready = Mock(), Mock(side_effect=[False, True])
        with patch.object(mac, 'job_pid', side_effect=[12, 12, None, 13, 13]), \
                patch.object(sp, 'run') as run, patch.object(mac.time, 'sleep'):
            mac.restart('CrossDesk', 'app', 12, ready, quit_app=quit_app)
            quit_app.assert_called_once_with(12)
            run.assert_called_once_with(['/bin/launchctl', 'kickstart', mac.target('CrossDesk')],
                                        check=True, timeout=5)
            self.assertEqual(ready.call_count, 2)
            ready.assert_called_with(13)

    def test_keepalive_no_double_start_and_no_signal_if_pid_changed(self):
        with patch.object(mac, 'job_pid', side_effect=[11, 12, 13]), \
                patch.object(sp, 'run') as run, patch.object(mac.time, 'sleep'):
            with self.assertRaises(RuntimeError):
                mac.restart('job', 'app', 12, Mock())
            run.assert_not_called()
            mac.restart('job', 'app', 12, lambda pid: pid == 13)
            run.assert_called_once_with(['/bin/launchctl', 'kill', 'SIGTERM', mac.target('job')],
                                        check=True, timeout=5)

    def test_timeout_does_not_force_kill_or_report_success(self):
        quit_app = Mock()
        with patch.object(mac, 'job_pid', return_value=12), patch.object(sp, 'run') as run, \
                patch.object(mac.time, 'monotonic', side_effect=[0, 50]), self.assertRaises(RuntimeError):
            mac.restart('job', 'app', 12, Mock(), quit_app=quit_app)
        run.assert_not_called()

    def test_crossdesk_only_refreshes_old_idle_managed_process(self):
        program = self.root / 'Contents/MacOS/CrossDesk'
        program.parent.mkdir(parents=True)
        program.touch()
        with patch.object(crossdesk, 'MAC_APP', self.root), patch.dict(os.environ, SSH_CONNECTION=''), \
                patch.object(mac, 'job_pid') as job, patch.object(sp, 'check_output') as ps, \
                patch.object(mac, 'mapped_binary') as mapped, patch.object(mac, 'idle_sockets') as idle, \
                patch.object(mac, 'restart') as restart:
            job.return_value, ps.return_value = None, ''
            self.assertEqual(crossdesk.mac_status('upgrade'), 0)
            ps.return_value = f'12 {program}\n'
            mapped.return_value = (program, 0)
            self.assertEqual(crossdesk.mac_status('upgrade'), 2)
            job.return_value = 12
            self.assertEqual(crossdesk.mac_status('check'), 2)
            with patch.dict(os.environ, SSH_CONNECTION='remote'):
                idle.return_value = False
                self.assertEqual(crossdesk.mac_status('upgrade'), 2)
                restart.assert_not_called()
                idle.return_value = True
                self.assertEqual(crossdesk.mac_status('upgrade'), 0)
            restart.assert_called_once()
            self.assertIs(restart.call_args.kwargs['quit_app'], crossdesk.quit_mac_app)
            ready = restart.call_args.args[3]
            self.assertFalse(ready(13))
            mapped.return_value = (program, program.stat().st_ino)
            self.assertTrue(ready(13))
            self.assertEqual(crossdesk.mac_status('upgrade'), 0)
            restart.assert_called_once()

    def test_ollama_only_refreshes_idle_managed_service_and_verifies_api(self):
        current = self.root / 'apps/ollama/current'
        current.mkdir(parents=True)
        (current / 'receipt.json').write_text('{"version":"v2"}')
        exe = current / 'ollama'
        exe.touch()
        data = {'version': {'version': '1'}, 'ps': {'models': [{}]}}
        with patch.object(mac, 'job_pid', return_value=None) as job, \
                patch.object(mac, 'mapped_binary', return_value=(current.parent / 'old/ollama', 2)) as mapped, \
                patch.object(ollama, 'api', side_effect=data.get) as api, \
                patch.object(mac, 'idle_sockets', return_value=False) as idle, patch.object(mac, 'restart') as restart:
            self.assertEqual(ollama.runtime_status(self.root, 'macos', True), 0)
            api.assert_not_called()
            job.return_value = 12
            self.assertEqual(ollama.runtime_status(self.root, 'macos'), 2)
            self.assertEqual(ollama.runtime_status(self.root, 'macos', True), 2)
            data['ps']['models'] = []
            self.assertEqual(ollama.runtime_status(self.root, 'macos', True), 2)
            restart.assert_not_called()
            idle.return_value = True
            self.assertEqual(ollama.runtime_status(self.root, 'macos', True), 0)
            restart.assert_called_once()
            ready = restart.call_args.args[3]
            mapped.return_value = (exe, exe.stat().st_ino)
            self.assertFalse(ready(13))
            data['version']['version'] = '2'
            self.assertTrue(ready(13))
            self.assertEqual(ollama.runtime_status(self.root, 'macos', True), 0)
            restart.assert_called_once()

    def test_pending_restart_does_not_block_other_upgrades(self):
        steps = [dict(component=name, action=action, command=['fixture'])
                 for action in ('upgrade', 'check') for name in ('crossdesk', 'ruff')]
        with patch.object(engine, 'sudo_session'), patch('os.geteuid', return_value=1000), \
                patch.object(engine, 'stream_command', side_effect=[2, 0, 2, 0]) as stream:
            self.assertEqual(engine.execute(steps, REPO, self.root, 'macos'), 2)
            self.assertEqual(stream.call_count, 4)
        record = json.loads(next((self.root / 'data/workbench/runs').glob('*.json')).read_text())
        self.assertEqual(record['status'], 'pending')
        self.assertEqual(record['steps'][-1]['status'], 'ok')
        self.assertNotIn('验证通过', self.out.getvalue())
