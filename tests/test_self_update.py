"""Public self-upgrade command against local Git remotes; never pull the real checkout."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class SelfUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='wb update ')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.repo = self.base / 'checkout'
        self.writer = self.base / 'writer'
        self.remote = self.base / 'remote.git'
        self.root = self.base / 'Software'
        self.repo.mkdir()
        for directory in ('bin', 'lib', 'catalog', 'commands/self-update', 'commands/self-upgrade'):
            shutil.copytree(SOURCE / directory, self.repo / directory, ignore=shutil.ignore_patterns('__pycache__'))
        (self.repo / 'libexec').mkdir()
        for script in ('self-update.py', 'download_network.py', 'update_checks.py'):
            shutil.copy2(SOURCE / 'libexec' / script, self.repo / 'libexec' / script)
        (self.repo / '.gitignore').write_text('__pycache__/\n')
        (self.repo / 'payload').write_text('initial\n')
        self.git(self.repo, 'init', '-b', 'main')
        self.identity(self.repo)
        self.git(self.repo, 'add', '.')
        self.git(self.repo, 'commit', '-m', 'initial')
        self.git(self.base, 'clone', '--bare', str(self.repo), str(self.remote))
        self.git(self.repo, 'remote', 'add', 'updates', str(self.remote))
        self.git(self.repo, 'fetch', 'updates')
        self.git(self.repo, 'branch', '--set-upstream-to=updates/main')
        self.git(self.base, 'clone', str(self.remote), str(self.writer))
        self.identity(self.writer)

    def git(self, repo, *args):
        return sp.check_output(['git', '-C', str(repo), *args], text=True, stderr=sp.DEVNULL).strip()

    def identity(self, repo):
        for key, value in (('user.name', 'Test'), ('user.email', 'test@example.invalid'), ('commit.gpgsign', 'false')):
            self.git(repo, 'config', key, value)

    def push_update(self):
        (self.writer / 'payload').write_text('updated\n')
        self.git(self.writer, 'add', '.')
        self.git(self.writer, 'commit', '-m', 'upstream update')
        self.git(self.writer, 'push', 'origin', 'main')
        return self.git(self.writer, 'rev-parse', 'HEAD')

    def cli(self, *args, repo=None):
        return sp.run([sys.executable, '-B', str((repo or self.repo) / 'bin/workbench'), *args],
                      cwd=self.base, env=dict(os.environ, SOFTWARE_HOME=str(self.root)),
                      capture_output=True, text=True, timeout=20)

    def test_inspection_reports_new_head_without_fetch_or_pull(self):
        before = self.git(self.repo, 'rev-parse', 'HEAD')
        expected = self.push_update()
        result = self.cli('self-update', '--json')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['items'][0]['latest'], expected)
        self.assertEqual(self.git(self.repo, 'rev-parse', 'HEAD'), before)
        self.assertEqual(self.git(self.repo, 'rev-parse', 'updates/main'), before)
        self.assertFalse(self.root.exists())

    def test_public_command_fast_forwards_configured_upstream_from_any_cwd(self):
        expected = self.push_update()
        result = self.cli('self-upgrade')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(self.repo, 'rev-parse', 'HEAD'), expected)
        self.assertIn('updates/main', result.stdout)
        self.assertIn('Workbench 已更新', result.stdout)
        self.assertEqual((self.repo / 'payload').read_text(), 'updated\n')
        self.assertEqual(self.git(self.repo, 'status', '--porcelain'), '')
        runs = list((self.root / 'data/workbench/runs').glob('*.json'))
        self.assertEqual(json.loads(runs[0].read_text())['status'], 'ok')
        again = self.cli('self-upgrade')
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn('已包含上游更新', again.stdout)

    def test_preview_help_and_completion_never_write_or_fetch(self):
        before = self.git(self.repo, 'rev-parse', 'updates/main')
        self.push_update()
        for host in ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'):
            result = self.cli('--platform', host, 'self-upgrade', '--plan', '--json')
            self.assertEqual(result.returncode, 0, result.stderr)
            steps = json.loads(result.stdout)['steps']
            self.assertEqual(len(steps), 1)
            self.assertEqual(steps[0]['component'], 'self-upgrade')
            self.assertEqual(steps[0]['command'][-1], 'upgrade')
        self.assertEqual(self.git(self.repo, 'rev-parse', 'updates/main'), before)
        self.assertFalse(self.root.exists())
        for flag in ('--help', 'help'):
            result = self.cli('self-upgrade', flag)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('workbench self-upgrade [--plan', result.stdout)
            self.assertNotIn('self-upgrade update', result.stdout)
        self.assertIn('self-upgrade:', self.cli('--complete', 'components').stdout)
        self.assertIn('self-upgrade:', self.cli('--complete', 'component-groups').stdout)
        self.assertEqual(self.cli('--complete', 'actions', 'self-upgrade').stdout, '')
        self.assertNotEqual(self.cli('self-upgrade', '--force').returncode, 0)
        self.assertFalse(self.root.exists())

    def test_local_changes_and_untracked_files_are_preserved_without_fetch(self):
        before = self.git(self.repo, 'rev-parse', 'updates/main')
        self.push_update()
        for name, staged in (('payload', False), ('payload', True), ('private.txt', False)):
            with self.subTest(name=name, staged=staged):
                path = self.repo / name
                original = path.read_bytes() if path.exists() else None
                path.write_text('keep my work\n')
                if staged:
                    self.git(self.repo, 'add', name)
                result = self.cli('self-upgrade')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('未提交修改', result.stdout + result.stderr)
                self.assertEqual(path.read_text(), 'keep my work\n')
                self.assertEqual(self.git(self.repo, 'rev-parse', 'updates/main'), before)
                self.assertEqual(self.git(self.repo, 'stash', 'list'), '')
                if staged:
                    self.git(self.repo, 'restore', '--staged', name)
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)

    def test_divergence_never_rebases_even_when_git_preferences_request_it(self):
        (self.repo / 'local-only').write_text('local work')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, 'commit', '-m', 'local commit')
        before = self.git(self.repo, 'rev-parse', 'HEAD')
        self.push_update()
        self.git(self.repo, 'config', 'pull.rebase', 'true')
        self.git(self.repo, 'config', 'merge.autoStash', 'true')
        result = self.cli('self-upgrade')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('拉取失败', result.stdout + result.stderr)
        self.assertEqual(self.git(self.repo, 'rev-parse', 'HEAD'), before)
        self.assertEqual(self.git(self.repo, 'status', '--porcelain'), '')
        self.assertEqual(self.git(self.repo, 'stash', 'list'), '')

    def test_detached_missing_upstream_and_in_progress_operation_have_clear_errors(self):
        self.git(self.repo, 'checkout', '--detach')
        self.assertIn('detached HEAD', self.cli('self-upgrade').stdout)
        self.git(self.repo, 'checkout', 'main')
        self.git(self.repo, 'branch', '--unset-upstream')
        self.assertIn('上游', self.cli('self-upgrade').stdout)
        (self.repo / '.git/rebase-merge').mkdir()
        self.assertIn('未完成的 Git 操作', self.cli('self-upgrade').stdout)

    def test_source_archive_reports_git_requirement(self):
        shutil.rmtree(self.repo / '.git')
        result = self.cli('self-upgrade')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Git 检出目录', result.stdout)

    def test_retry_after_tls_eof_rechecks_for_new_local_changes(self):
        expected = self.push_update()
        shim = self.base / 'git'
        shim.write_text('#!/bin/sh\n'
                        'if [ "$3" = pull ] && [ ! -f "$2/.git/failed-once" ]; then\n'
                        '  touch "$2/.git/failed-once" "$2/untracked"\n'
                        '  echo "TLS connect error: unexpected EOF" >&2; exit 128\n'
                        'fi\nexec "' + shutil.which('git') + '" "$@"\n')
        shim.chmod(0o755)
        from unittest.mock import patch
        with patch.dict(os.environ, PATH=str(self.base) + os.pathsep + os.environ['PATH']):
            result = self.cli('self-upgrade')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('[RETRY]', result.stdout)
        self.assertIn('未提交修改', result.stdout)
        self.assertNotEqual(self.git(self.repo, 'rev-parse', 'HEAD'), expected)
        self.assertTrue((self.repo / 'untracked').is_file())

    def test_unreachable_remote_keeps_checkout(self):
        before = self.git(self.repo, 'rev-parse', 'HEAD')
        self.git(self.repo, 'remote', 'set-url', 'updates', str(self.base / 'missing.git'))
        result = self.cli('self-upgrade')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('拉取失败', result.stdout)
        self.assertEqual(self.git(self.repo, 'rev-parse', 'HEAD'), before)

    def test_git_worktree_with_git_file_is_supported(self):
        linked = self.base / 'linked checkout'
        self.git(self.repo, 'worktree', 'add', '-b', 'linked', str(linked))
        self.git(linked, 'branch', '--set-upstream-to=updates/main')
        expected = self.push_update()
        result = self.cli('self-upgrade', repo=linked)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(linked, 'rev-parse', 'HEAD'), expected)

    def test_next_invocation_uses_the_updated_entry_point(self):
        (self.writer / 'bin/workbench').write_text('print("UPDATED_WORKBENCH")\n')
        self.push_update()
        result = self.cli('self-upgrade')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.cli('--version').stdout.strip(), 'UPDATED_WORKBENCH')

    def test_bash_completes_self_update_flags_for_wb(self):
        script = '''source "$1"
COMP_WORDS=(wb self-upgrade --)
COMP_CWORD=2
_workbench_complete
printf '%s\\n' "${COMPREPLY[@]}"
complete -p wb
'''
        result = sp.run(['/bin/bash', '-c', script, 'completion-test',
                         str(SOURCE / 'config/shell/completions/workbench.bash')],
                        capture_output=True, text=True, check=True)
        self.assertTrue({'--help', '--plan', '--json'} <= set(result.stdout.splitlines()))
        self.assertIn('_workbench_complete wb', result.stdout)


if __name__ == '__main__':
    unittest.main()
