"""Exercise Linux runtime checks against disposable /proc and systemd fixtures."""
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'libexec'))
import crossdesk
import linux_runtime as linux
import ollama


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.proc = self.root / 'proc'
        self.pid = self.proc / '123'
        self.pid.mkdir(parents=True)
        self.enterContext(patch.object(linux, 'PROC', self.proc))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.env = {'XDG_SESSION_ID': '5', 'DISPLAY': ':1', 'XDG_RUNTIME_DIR': f'/run/user/{os.getuid()}'}
        self.enterContext(patch.dict(os.environ, self.env, clear=True))
        (self.pid / 'environ').write_bytes(b'\0'.join(f'{k}={v}'.encode() for k, v in self.env.items()))
        (self.pid / 'cmdline').write_bytes(b'crossdesk-bin\0--autostart\0')

    def test_ssh_reopens_in_original_session_without_copying_private_environment(self):
        (self.pid / 'environ').write_bytes((self.pid / 'environ').read_bytes() +
            b'\0LD_PRELOAD=/tmp/bad.so\0API_TOKEN=secret\0SSH_CLIENT=remote')
        with patch.dict(os.environ, DISPLAY='localhost:10.0', SSH_CONNECTION='remote', XDG_SESSION_ID='99'), \
                patch.object(sp, 'run') as probe:
            command = linux.desktop_command(123, 'launcher', 'app.log')
        for cmd in (command, probe.call_args.args[0]):
            self.assertEqual(cmd[:2], ['/usr/bin/systemd-run', '--user'])
            self.assertIn('DISPLAY=:1', cmd)
            self.assertIn('XDG_SESSION_ID=5', cmd)
            self.assertNotIn('secret', str(cmd))
            self.assertNotIn('SSH_', str(cmd))
            self.assertNotIn('LD_PRELOAD', str(cmd))
        self.assertEqual(command[-2:], ['launcher', '--autostart'])

    def test_gamescope_detaches_even_without_ssh(self):
        (self.pid / 'environ').write_bytes(b'DISPLAY=:1\0XDG_CURRENT_DESKTOP=gamescope\0SteamGameId=9'
                                          b'\0XDG_SESSION_ID=5\0WINIT_X11_SCALE_FACTOR=1.5')
        with patch.object(sp, 'run'):
            cmd = linux.desktop_command(123, 'launcher', 'app.log')
        self.assertIn('--collect', cmd)
        self.assertIn('XDG_CURRENT_DESKTOP=gamescope', cmd)
        self.assertIn('WINIT_X11_SCALE_FACTOR=1.5', cmd)
        self.assertIn('SteamGameId=9', cmd)

    def test_no_signal_if_display_fails_or_connection_appears_during_probe(self):
        launcher = self.root / 'launcher'
        launcher.touch(mode=0o700)
        with patch.object(os, 'pidfd_open', create=True, side_effect=lambda _: os.open(os.devnull, os.O_RDONLY)), \
                patch.object(linux.signal, 'pidfd_send_signal', create=True) as send, \
                patch.object(linux, 'idle_sockets', side_effect=[True, True, False]), \
                patch.object(sp, 'run', side_effect=[sp.CalledProcessError(1, 'probe'), None]):
            for reason in ('图形会话', '远程会话'):
                with self.assertRaisesRegex(linux.Pending, reason):
                    linux.restart_desktop(123, launcher, self.root / 'app.log', lambda: True, lambda: False)
            send.assert_not_called()

    def test_invalid_display_or_custom_command_deferred(self):
        for env in (b'', b'DISPLAY=localhost:10.0', b'WAYLAND_DISPLAY=/tmp/other',
                    b'DISPLAY=:0\0XDG_RUNTIME_DIR=/tmp/other'):
            (self.pid / 'environ').write_bytes(env)
            with self.assertRaises(linux.Pending):
                linux.desktop_session(123)
        (self.pid / 'environ').write_bytes(b'WAYLAND_DISPLAY=wayland-0')
        self.assertEqual(linux.desktop_session(123)[0]['WAYLAND_DISPLAY'], 'wayland-0')
        (self.pid / 'cmdline').write_bytes(b'crossdesk-bin\0--custom\0')
        with self.assertRaises(linux.Pending):
            linux.desktop_session(123)

    def test_idle_requires_known_tcp_sockets_and_no_data_connections(self):
        net = self.pid / 'net'
        net.mkdir()
        (self.pid / 'fd').mkdir()
        for slot in ('111', '112', '113'):
            (self.pid / 'fd' / slot).symlink_to(f'socket:[{slot}]')
        tcp = net / 'tcp'
        (net / 'udp').write_text('header\n')
        tcp.write_text('header\n 0: 0100007F:2CAA 00000000:0000 0A 0 0 0 0 0 111\n')
        self.assertTrue(linux.idle_sockets(123, listener=11434))
        self.assertFalse(linux.idle_sockets(123, listener=443))
        normal = tcp.read_text()
        tcp.write_text(normal.replace('0A 0 ', '0A 00000000:00000001 '))
        self.assertFalse(linux.idle_sockets(123, signaling_port=9099))
        tcp.write_text(normal)
        tcp.write_text(tcp.read_text() + ' 1: 00000000:0000 0100007F:238B 01 0 0 0 0 0 112\n')
        self.assertFalse(linux.idle_sockets(123, listener=11434))
        self.assertTrue(linux.idle_sockets(123, signaling_port=9099))
        (net / 'udp').write_text('header\n 2: 0100007F:2CAA 00000000:0000 07 0 0 0 0 0 113\n')
        self.assertFalse(linux.idle_sockets(123, signaling_port=9099))

    def test_portable_crossdesk_checks_old_inode_but_does_not_launch_stopped_app(self):
        parent = self.root / 'apps/crossdesk'
        relative = 'payload/usr/lib/crossdesk/crossdesk-bin'
        program = parent / 'new' / relative
        program.parent.mkdir(parents=True)
        program.touch()
        (parent / 'current').symlink_to('new')
        old = parent / 'old' / relative
        old.parent.mkdir(parents=True)
        old.touch()
        link = self.pid / 'exe'
        with patch.object(linux, 'restart_desktop') as restart:
            self.assertEqual(crossdesk.linux_status(self.root, 'steamdeck', 'upgrade'), 0)
            link.symlink_to(program)
            self.assertEqual(crossdesk.linux_status(self.root, 'fedora', 'upgrade'), 0)
            link.unlink()
            link.symlink_to(old)
            self.assertEqual(crossdesk.linux_status(self.root, 'steamdeck', 'check'), 2)
            restart.assert_not_called()
            self.assertEqual(crossdesk.linux_status(self.root, 'steamdeck', 'upgrade'), 0)
            pid, launch, _, still_old, ready = restart.call_args.args
            self.assertEqual((pid, launch), (123, self.root / 'bin/crossdesk'))
            self.assertTrue(still_old())
            link.unlink()
            link.symlink_to(program)
            self.assertTrue(ready())
            self.assertFalse(still_old())

    def test_native_replaced_file_and_multiple_instances(self):
        (self.pid / 'exe').symlink_to('/usr/lib/crossdesk/crossdesk-bin (deleted)')
        with patch.object(linux, 'matches', return_value=False), patch.object(linux, 'restart_desktop') as restart:
            self.assertEqual(crossdesk.linux_status(self.root, 'debian', 'check'), 2)
            restart.assert_not_called()
            self.assertEqual(crossdesk.linux_status(self.root, 'ubuntu', 'upgrade'), 0)
            self.assertEqual(restart.call_args.args[1], Path('/usr/bin/crossdesk'))
            (self.proc / '124').mkdir()
            (self.proc / '124/exe').symlink_to('/usr/lib/crossdesk/crossdesk-bin')
            self.assertEqual(crossdesk.linux_status(self.root, 'ubuntu', 'upgrade'), 2)
            restart.assert_called_once()

    def test_unit_missing_inactive_and_wrong_fragment(self):
        with patch.object(sp, 'run') as run:
            for output in ('LoadState=not-found\n', 'ActiveState=inactive\nMainPID=0\n'):
                run.return_value = sp.CompletedProcess([], 0, output, '')
                self.assertIsNone(linux.service_pid('unit', '/file'))
            run.return_value = sp.CompletedProcess([], 0, 'ActiveState=active\nMainPID=123\nFragmentPath=/other\n', '')
            with self.assertRaises(linux.Pending):
                linux.service_pid('unit', '/file')
            self.assertEqual(linux.service_pid('unit', '/other'), 123)

    def test_ollama_busy_unmanaged_and_new_version(self):
        parent = self.root / 'apps/ollama'
        exe = parent / 'new/bin/ollama'
        exe.parent.mkdir(parents=True)
        exe.touch()
        (parent / 'current').symlink_to('new')
        (parent / 'new/receipt.json').write_text(json.dumps({'version': 'v2'}))
        old = parent / 'old/bin/ollama'
        old.parent.mkdir(parents=True)
        old.touch()
        link = self.pid / 'exe'
        data = {'version': {'version': '1'}, 'ps': {'models': [{}]}}
        def upgrade():
            return ollama.runtime_status(self.root, 'steamdeck', True)
        with patch.object(linux, 'service_pid', return_value=None) as job, \
                patch.object(linux, 'idle_sockets', return_value=False) as idle, \
                patch.object(ollama, 'api', side_effect=data.get), patch.object(linux, 'restart_service') as restart:
            self.assertEqual(upgrade(), 0)
            job.return_value = 123
            link.symlink_to('/other/ollama')
            self.assertEqual(upgrade(), 2)
            link.unlink()
            link.symlink_to(old)
            self.assertEqual(upgrade(), 2)
            data['ps']['models'] = []
            self.assertEqual(upgrade(), 2)
            idle.return_value = True
            self.assertEqual(ollama.runtime_status(self.root, 'ubuntu'), 2)
            restart.assert_not_called()
            self.assertEqual(upgrade(), 0)
            restart.assert_called_once()
            ready = restart.call_args.args[3]
            data['version']['version'] = '2'
            self.assertFalse(ready(123))
            link.unlink()
            link.symlink_to(exe)
            self.assertTrue(ready(123))
            self.assertEqual(upgrade(), 0)
            restart.assert_called_once()

    def test_try_restart_rechecks_pid_and_waits_for_new_process(self):
        with patch.object(linux, 'service_pid', side_effect=[None, 123, 123, 124, 124]), \
                patch.object(sp, 'run') as run, patch.object(linux.time, 'sleep'):
            with self.assertRaises(linux.Pending):
                linux.restart_service('unit', '/file', 123, lambda _: True)
            run.assert_not_called()
            with patch.object(linux, 'matches', side_effect=[PermissionError(), True]) as verify:
                linux.restart_service('unit', '/file', 123, lambda new: verify(new, 'binary'))
                self.assertEqual(verify.call_count, 2)
            run.assert_called_once_with(['systemctl', '--user', 'try-restart', 'unit'], check=True, timeout=50)


@unittest.skipUnless(sys.platform == 'linux', 'requires real Linux procfs')
class LiveProcTests(unittest.TestCase):
    def test_own_listener_and_connection(self):
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen()
            address = server.getsockname()
            self.assertTrue(linux.idle_sockets(os.getpid(), listener=address[1]))
            with socket.create_connection(address):
                self.assertFalse(linux.idle_sockets(os.getpid(), listener=address[1]))
                with server.accept()[0]:
                    self.assertFalse(linux.idle_sockets(os.getpid(), listener=address[1]))
