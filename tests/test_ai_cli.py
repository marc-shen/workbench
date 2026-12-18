"""Exercise installer boundaries with executable fixtures, without touching real CLIs."""
import io
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'libexec'))
sys.path.insert(0, str(REPO / 'lib'))
import ai_cli as ai
from workbench.cli import workflow, load_profile
from workbench.engine import plan
from workbench.registry import discover
from workbench.privilege import needs_admin


def executable(path, text='2.3.4'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\nprintf "%s\\n" ' + repr(text) + '\n')
    path.chmod(0o755)
    return path


class AiCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ai cli test '")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve() / 'home'
        self.root = self.home / 'Software'
        self.home.mkdir()
        home = patch.object(ai.Path, 'home', return_value=self.home)
        home.start(); self.addCleanup(home.stop)
        which = patch.object(ai.shutil, 'which', return_value=None)
        which.start(); self.addCleanup(which.stop)

    def test_all_platform_workflows_include_clis_without_extra_providers_or_sudo(self):
        specs = discover(REPO, self.root)
        names = ('claude-code', 'opencode', 'codex')
        for host in ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'):
            profiles = ['workstation', host] if host in ('macos', 'steamdeck') else ['workstation', 'scientific']
            for name in names:
                steps = plan(specs, name, 'install', [], REPO, self.root, host)
                self.assertEqual([s['component'] for s in steps], [name])
                self.assertFalse(needs_admin(steps))
            for profile in profiles:
                for action in ('install', 'upgrade', 'check'):
                    steps = workflow(specs, action, [profile], REPO, self.root, host)
                    for name in names:
                        self.assertEqual(sum(s['component'] == name and s['action'] == action for s in steps),
                                         0 if action == 'upgrade' else 1)
        self.assertFalse(set(names) & {i['component'] for i in load_profile(REPO, 'base')['install']})
        self.assertFalse(self.root.exists())

    def test_missing_inspection_is_read_only(self):
        for name in ('claude-code', 'opencode', 'codex'):
            self.assertEqual(ai.inspect(self.root, name, ai.configuration(name), probe=True), 1)
        self.assertFalse(self.root.exists())

    def test_download_proxy_uses_running_mihomo_and_respects_direct_and_explicit_proxy(self):
        config = self.root / 'config/mihomo/config.yaml'
        config.parent.mkdir(parents=True)
        config.write_text('')
        with patch.dict(os.environ, {}, clear=True), patch.object(ai.urllib.request, 'build_opener') as build:
            for mode in ('rule', 'global', 'direct'):
                build.return_value.open.return_value = io.BytesIO(json.dumps({'mode': mode, 'mixed-port': 2080}).encode())
                result = ai.download_environment(self.root)
                self.assertEqual(result.get('https_proxy'), None if mode == 'direct' else 'http://127.0.0.1:2080')
            with patch.dict(os.environ, HTTPS_PROXY='http://explicit:1234'):
                build.reset_mock()
                self.assertEqual(ai.download_environment(self.root)['HTTPS_PROXY'], 'http://explicit:1234')
                build.assert_not_called()
            build.return_value.open.side_effect = OSError('service stopped')
            self.assertNotIn('https_proxy', ai.download_environment(self.root))

    def test_official_installer_gets_scoped_curl_adapter_and_original_arguments(self):
        real_curl = self.home / 'real-curl'
        real_curl.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        real_curl.chmod(0o755)
        spec = ai.configuration('codex')
        with self.fake_installer('curl --version > adapter-args\n'), \
                patch.object(ai.shutil, 'which', return_value=str(real_curl)):
            ai.run_installer(self.root, 'codex', spec, self.home / 'installer.sh')
        self.assertEqual((self.home / 'adapter-args').read_text(), '--version\n')

    def test_existing_native_install_is_adopted_and_repeat_install_never_downloads(self):
        for name in ('claude-code', 'opencode', 'codex'):
            spec = ai.configuration(name)
            executable(ai.native_path(self.root, name))
            with patch.object(ai, 'download_installer') as download:
                ai.install(self.root, name, spec)
                before = (self.root / 'apps' / name / 'current').resolve()
                ai.install(self.root, name, spec)
                self.assertEqual(before, (self.root / 'apps' / name / 'current').resolve())
                download.assert_not_called()
            self.assertEqual(ai.inspect(self.root, name, spec, probe=True), 0)

    def test_wrapper_quotes_paths_forwards_arguments_and_disables_claude_updater(self):
        target = ai.native_path(self.root, 'claude-code')
        executable(target)
        ai.install(self.root, 'claude-code', ai.configuration('claude-code'))
        target.write_text('#!/bin/sh\nprintf "%s\\n" "$DISABLE_AUTOUPDATER" "$@"\n')
        result = sp.run([self.root / 'bin/claude', 'a b', '$(echo wrong)'], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), ['1', 'a b', '$(echo wrong)'])

    def test_broken_managed_entry_fails_check_and_install_repairs_it(self):
        spec = ai.configuration('codex')
        executable(ai.native_path(self.root, 'codex'))
        ai.install(self.root, 'codex', spec)
        (self.root / 'bin/codex').unlink()
        self.assertEqual(ai.inspect(self.root, 'codex', spec, probe=True), 1)
        ai.install(self.root, 'codex', spec)
        self.assertEqual(ai.inspect(self.root, 'codex', spec, probe=True), 0)

    def test_v1_is_preserved_and_update_requires_explicit_migration(self):
        target = executable(ai.native_path(self.root, 'opencode'), '1.9.0')
        spec = ai.configuration('opencode')
        ai.install(self.root, 'opencode', spec)
        with patch.object(ai, 'download_installer') as download:
            with self.assertRaisesRegex(RuntimeError, '--migrate-v1'):
                ai.install(self.root, 'opencode', spec, update=True)
            download.assert_not_called()
        self.assertEqual(ai.version(target), '1.9.0')

    def fake_installer(self, content):
        script = self.home / 'installer.sh'
        script.write_text('#!/bin/sh\n' + content)
        return patch.object(ai, 'download_installer', return_value=script)

    def test_codex_installer_uses_custom_bin_dir_and_is_noninteractive(self):
        script = '''set -eu
test "$CODEX_NON_INTERACTIVE" = 1
test -z "${CODEX_RELEASE:-}"
test -z "${CODEX_INSTALL_DAEMON_ONLY:-}"
mkdir -p "$CODEX_INSTALL_DIR"
printf '#!/bin/sh\\necho codex-cli 0.200.0\\n' > "$CODEX_INSTALL_DIR/codex"
chmod +x "$CODEX_INSTALL_DIR/codex"
'''
        with self.fake_installer(script), patch.dict(os.environ, CODEX_RELEASE='alpha', CODEX_INSTALL_DAEMON_ONLY='1'):
            ai.install(self.root, 'codex', ai.configuration('codex'))
        data = ai.record(self.root, 'codex')
        self.assertEqual(data['version'], '0.200.0')
        self.assertEqual(data['backend'], 'official-installer')
        self.assertEqual(len(data['installer_sha256']), 64)

    def test_failed_opencode_update_restores_binary_and_does_not_publish(self):
        target = executable(ai.native_path(self.root, 'opencode'))
        spec = ai.configuration('opencode')
        ai.install(self.root, 'opencode', spec)
        old = (self.root / 'apps/opencode/current').resolve()
        for failure in (False, True):
            def corrupt(*args):
                target.write_text('#!/bin/sh\nexit 1\n')
                if failure:
                    raise sp.CalledProcessError(1, 'installer')
            with self.fake_installer('exit 0\n'), patch.object(ai, 'run_installer', side_effect=corrupt):
                with self.assertRaises((RuntimeError, sp.CalledProcessError)):
                    ai.install(self.root, 'opencode', spec, update=True)
            self.assertEqual(ai.version(target), '2.3.4')
            self.assertEqual((self.root / 'apps/opencode/current').resolve(), old)

    def test_explicit_v1_migration_publishes_validated_v2(self):
        target = executable(ai.native_path(self.root, 'opencode'), '1.9.0')
        with self.fake_installer('exit 0\n'), patch.object(ai, 'run_installer', side_effect=lambda *args: executable(target, '2.0.0')):
            ai.install(self.root, 'opencode', ai.configuration('opencode'), update=True, migrate_v1=True)
        self.assertEqual(ai.record(self.root, 'opencode')['version'], '2.0.0')

    def test_failed_opencode_update_restores_original_relative_symlink(self):
        target = ai.native_path(self.root, 'opencode')
        original = executable(target.parent / 'versions/old')
        target.symlink_to('versions/old')
        def replace_link(*args):
            target.unlink()
            executable(target, 'invalid')
        with self.fake_installer('exit 0\n'), patch.object(ai, 'run_installer', side_effect=replace_link):
            with self.assertRaises(RuntimeError):
                ai.install(self.root, 'opencode', ai.configuration('opencode'), update=True)
        self.assertEqual(os.readlink(target), 'versions/old')
        self.assertEqual(ai.version(original), '2.3.4')

    def test_version_probe_rejects_broken_or_hanging_binary(self):
        target = executable(self.home / 'broken', 'not a version')
        self.assertIsNone(ai.version(target))
        with patch.object(ai.sp, 'run', side_effect=sp.TimeoutExpired('probe', 30)):
            self.assertIsNone(ai.version(target))

    def test_version_probe_accepts_real_cli_labels_and_v_prefix(self):
        for label, expected in [('opencode v2.4.3', '2.4.3'), ('codex-cli 0.200.0', '0.200.0'),
                                ('2.1.326 (Claude Code)', '2.1.326'), ('opencode v2.4.3-beta.1', '2.4.3-beta.1')]:
            with self.subTest(label=label):
                self.assertEqual(ai.version(executable(self.home / 'tool', label)), expected)

    def test_download_rejects_html_and_does_not_reuse_stale_script(self):
        spec = ai.configuration('codex')
        folder = self.root / 'downloads/codex'
        folder.mkdir(parents=True)
        (folder / 'install.sh').write_text('#!/bin/sh\nexit 0\n')
        def download(command, **kwargs):
            Path(command[command.index('--output') + 1]).write_text('<html><title>App unavailable in region | Claude by Anthropic</title></html>')
        with patch.object(ai, 'run', side_effect=download):
            with self.assertRaisesRegex(RuntimeError, '收到 HTML 页面：App unavailable in region'):
                ai.download_installer(self.root, 'codex', spec)
        self.assertEqual((folder / 'install.sh').read_text(), '#!/bin/sh\nexit 0\n')

    def test_claude_downloads_official_bootstrap_and_checks_shell_syntax_before_publication(self):
        spec = ai.configuration('claude-code')
        original_run = ai.run
        def download(command, **kwargs):
            if command[0] == 'curl':
                self.assertEqual(command[-1], 'https://downloads.claude.ai/claude-code-releases/bootstrap.sh')
                Path(command[command.index('--output') + 1]).write_text('#!/bin/bash\nexit 0\n')
            else:
                self.assertEqual(command[:2], ['/bin/bash', '-n'])
                return original_run(command, **kwargs)
        with patch.object(ai, 'run', side_effect=download):
            script = ai.download_installer(self.root, 'claude-code', spec)
        self.assertEqual(script.read_text(), '#!/bin/bash\nexit 0\n')
        self.assertFalse(script.with_name('install.sh.download').exists())

    def test_codex_falls_back_to_official_github_and_records_actual_source(self):
        spec = ai.configuration('codex')
        original_run = ai.run
        urls = []
        def download(command, **kwargs):
            if command[0] != 'curl':
                return original_run(command, **kwargs)
            urls.append(command[-1])
            if command[-1] == spec['url']:
                raise sp.CalledProcessError(56, command)
            Path(command[command.index('--output') + 1]).write_text('''#!/bin/sh
set -eu
test "$CODEX_INSTALLER_USE_RELEASES_OPENAI_COM" = 0
mkdir -p "$CODEX_INSTALL_DIR"
printf '#!/bin/sh\\necho codex-cli 0.201.0\\n' > "$CODEX_INSTALL_DIR/codex"
chmod +x "$CODEX_INSTALL_DIR/codex"
''')
        with patch.object(ai, 'run', side_effect=download):
            ai.install(self.root, 'codex', spec)
        self.assertEqual(urls, [spec['url'], spec['fallback_url']])
        self.assertEqual(ai.record(self.root, 'codex')['url'], spec['fallback_url'])
        self.assertEqual(ai.record(self.root, 'codex')['version'], '0.201.0')

    def test_successful_primary_download_does_not_use_fallback(self):
        spec = ai.configuration('codex')
        original_run = ai.run
        urls = []
        def download(command, **kwargs):
            if command[0] == 'curl':
                urls.append(command[-1])
                Path(command[command.index('--output') + 1]).write_text('#!/bin/sh\nexit 0\n')
            else:
                return original_run(command, **kwargs)
        with patch.object(ai, 'run', side_effect=download):
            script = ai.download_installer(self.root, 'codex', spec)
        self.assertEqual(script.name, 'install.sh')
        self.assertEqual(urls, [spec['url']])


if __name__ == '__main__':
    unittest.main()
