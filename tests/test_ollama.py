import io
import json
import os
from pathlib import Path
import plistlib
import subprocess as sp
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'libexec'))
sys.path.insert(0, str(REPO / 'lib'))
import ollama as ol
from workbench.registry import discover
from workbench.engine import plan


def release():
    names = ['ollama-darwin.tgz', 'ollama-linux-amd64.tar.zst', 'ollama-linux-arm64.tar.zst']
    return dict(tag_name='v1.2.3', assets=[dict(name=n, digest='sha256:' + 'a' * 64,
        browser_download_url=f'{ol.UPSTREAM}/releases/download/v1.2.3/{n}') for n in names])


class OllamaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ollama test ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / 'Software with spaces'
        self.root.mkdir()

    def test_official_assets_for_all_platforms_and_architectures(self):
        for host in ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'):
            for arch in ('arm64', 'aarch64', 'x86_64'):
                asset, digest = ol.select_asset(release(), host, arch)
                self.assertEqual(digest, 'a' * 64)
                expected = 'darwin' if host == 'macos' else 'amd64' if arch == 'x86_64' else 'arm64'
                self.assertIn(expected, asset['name'])
        for key, value in [('digest', None), ('browser_download_url', 'https://example.com/payload')]:
            data = release(); data['assets'][0][key] = value
            with self.assertRaises(RuntimeError):
                ol.select_asset(data, 'macos', 'arm64')
        with self.assertRaises(RuntimeError):
            ol.select_asset(release(), 'ubuntu', 'riscv64')

    def test_release_query_uses_common_downloader_instead_of_unbounded_curl(self):
        data = release()
        def fetch(url, path):
            self.assertEqual(url, 'https://api.github.com/repos/ollama/ollama/releases/latest')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
        with patch.object(ol, 'fetch', side_effect=fetch), patch.object(ol.sp, 'run') as run:
            self.assertEqual(ol.latest(self.root), data)
            run.assert_not_called()

    def test_release_query_gh_fallback_is_bounded_and_uses_download_proxy(self):
        with patch.object(ol, 'fetch', side_effect=sp.CalledProcessError(35, ['curl'])), \
                patch.object(ol.shutil, 'which', return_value='/usr/bin/gh'), \
                patch.dict(os.environ, PROFILE_DOWNLOAD_PROXY='http://127.0.0.1:2080'), \
                patch.object(ol.sp, 'run', return_value=sp.CompletedProcess([], 0, json.dumps(release()), '')) as run:
            self.assertEqual(ol.latest(self.root), release())
            self.assertEqual(run.call_args.kwargs['timeout'], 45)
            self.assertEqual(run.call_args.kwargs['env']['https_proxy'], 'http://127.0.0.1:2080')

    def test_extract_rejects_path_traversal(self):
        package = self.root / 'bad.tgz'
        with tarfile.open(package, 'w:gz') as archive:
            entry = tarfile.TarInfo('../escaped'); entry.size = 1
            archive.addfile(entry, io.BytesIO(b'x'))
        with self.assertRaises(tarfile.FilterError):
            ol.extract(package, self.root / 'stage', self.root)
        self.assertFalse((self.root / 'escaped').exists())

    def test_install_verifies_before_switch_and_is_idempotent(self):
        package = self.root / 'fixture.tgz'
        with tarfile.open(package, 'w:gz') as archive:
            payload = b'#!/bin/sh\necho "ollama version 1.2.3"\n'
            entry = tarfile.TarInfo('ollama'); entry.size = len(payload); entry.mode = 0o755
            archive.addfile(entry, io.BytesIO(payload))
        data = release(); data['assets'][0]['digest'] = 'sha256:' + ol.digest(package)
        def fetch(url, destination):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(package.read_bytes())
        with patch.object(ol, 'latest', return_value=data) as latest, patch.object(ol, 'fetch', side_effect=fetch), patch.object(ol.platform, 'mac_ver', return_value=('14.0', (), '')):
            ol.install(self.root, 'macos')
            ol.install(self.root, 'macos')
            self.assertEqual(latest.call_count, 1)
        self.assertIn('1.2.3', ol.verify(ol.binary(self.root)))
        original = (self.root / 'apps/ollama/current').resolve()
        data['tag_name'] = 'v1.2.4'
        data['assets'][0]['browser_download_url'] = f'{ol.UPSTREAM}/releases/download/v1.2.4/ollama-darwin.tgz'
        with patch.object(ol, 'latest', return_value=data), patch.object(ol, 'fetch', side_effect=fetch), patch.object(ol, 'verify', side_effect=RuntimeError('bad binary')), patch.object(ol.platform, 'mac_ver', return_value=('14.0', (), '')):
            with self.assertRaisesRegex(RuntimeError, 'bad binary'):
                ol.install(self.root, 'macos', update=True)
        self.assertEqual((self.root / 'apps/ollama/current').resolve(), original)

    def test_launcher_sets_same_local_model_environment_with_spaces(self):
        target = self.root / 'show environment'
        target.write_text('#!/bin/sh\nprintf "%s\\n" "$OLLAMA_HOST" "$OLLAMA_MODELS" "$OLLAMA_NO_CLOUD" "$1"\n')
        target.chmod(0o755)
        launcher = self.root / 'bin/ollama'
        ol.write_launcher(launcher, target, self.root)
        result = sp.check_output([str(launcher), 'argument with spaces'], text=True).splitlines()
        self.assertEqual(result, [ol.HOST, str(self.root / 'data/ollama/models'), '1', 'argument with spaces'])

    def test_service_definitions_do_not_start_processes_on_apply(self):
        for host in ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'):
            path = self.root / (host + '.service')
            with patch.object(ol, 'verify'), patch.object(ol, 'service_path', return_value=path), patch.object(ol, 'run') as run:
                ol.apply(self.root, host)
            if host == 'macos':
                data = plistlib.loads(path.read_bytes())
                self.assertEqual(data['ProgramArguments'], [str(ol.binary(self.root)), 'serve'])
                run.assert_not_called()
            else:
                self.assertIn('ExecStart="' + str(ol.binary(self.root)) + '" serve', path.read_text())
                run.assert_called_once_with(['systemctl', '--user', 'daemon-reload'])

    def test_existing_server_is_not_taken_over(self):
        with patch.object(ol, 'api_ready', return_value=True), patch.object(ol.sp, 'run', return_value=sp.CompletedProcess([], 1)), patch.object(ol, 'apply') as apply:
            with self.assertRaisesRegex(RuntimeError, '已有其他'):
                ol.service(self.root, 'macos', 'start')
            apply.assert_not_called()

    def test_start_waits_for_api_and_only_controls_managed_service(self):
        for host in ('macos', 'ubuntu'):
            with patch.object(ol, 'api_ready', side_effect=[False, True]), patch.object(ol.sp, 'run', return_value=sp.CompletedProcess([], 1)), patch.object(ol, 'apply') as apply, patch.object(ol, 'run') as run:
                self.assertEqual(ol.service(self.root, host, 'start'), 0)
            apply.assert_called_once_with(self.root, host)
            commands = [call.args[0] for call in run.call_args_list]
            if host == 'macos':
                self.assertEqual(commands[0][:2], ['launchctl', 'bootstrap'])
            else:
                self.assertEqual(commands, [['systemctl', '--user', 'enable', ol.UNIT],
                                            ['systemctl', '--user', 'restart', ol.UNIT]])

    def test_pull_defaults_to_embedding_model_and_requires_running_server(self):
        with patch.dict(os.environ, SOFTWARE_HOME=str(self.root)), patch.object(sys, 'argv', ['ollama.py', 'pull']), patch.object(ol, 'api_ready', return_value=True), patch.object(ol, 'run') as run:
            self.assertEqual(ol.main(), 0)
            run.assert_called_once_with([ol.binary(self.root), 'pull', ol.MODEL])
        with patch.object(sys, 'argv', ['ollama.py', 'pull']), patch.object(ol, 'api_ready', return_value=False), patch.object(ol, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'start'):
                ol.main()
            run.assert_not_called()

    def test_checksum_failure_does_not_publish_install(self):
        data = release()
        def fetch(url, path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'corrupt download')
        with patch.object(ol, 'latest', return_value=data), patch.object(ol, 'fetch', side_effect=fetch), patch.object(ol.platform, 'mac_ver', return_value=('14.0', (), '')):
            with self.assertRaisesRegex(RuntimeError, 'SHA256'):
                ol.install(self.root, 'macos')
        self.assertFalse(ol.binary(self.root).exists())
        self.assertFalse((self.root / 'apps/ollama/current').exists())

    def test_plans_all_platforms_without_execution(self):
        components = discover(REPO, self.root)
        for host in ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'):
            steps = plan(components, 'ollama', 'install', [], REPO, self.root, host)
            self.assertEqual(steps[-1]['component'], 'ollama')
            self.assertEqual(len(steps), 1 if host == 'macos' else 2)


if __name__ == '__main__':
    unittest.main()
