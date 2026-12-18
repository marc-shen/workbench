"""Group expansion and execution use the same member handlers and operation lock."""
import contextlib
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
sys.path.insert(0, str(REPO / 'lib'))
from workbench.engine import execute, plan
from workbench.registry import discover

MEMBERS = ['claude-code', 'opencode', 'codex']


class AiGroupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ai group ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / 'Software'
        self.specs = discover(REPO, self.root)

    def cli(self, *args):
        return sp.run([sys.executable, '-B', str(REPO / 'bin/workbench'), '--prefix', str(self.root), *args],
                      capture_output=True, text=True)

    def test_public_plans_expand_each_action_on_every_platform_without_writes(self):
        for platform in ('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'):
            for action in ('install', 'upgrade', 'list', 'check'):
                result = self.cli('--platform', platform, 'ai-agent', action, '--plan', '--json')
                self.assertEqual(result.returncode, 0, result.stderr)
                steps = json.loads(result.stdout)['steps']
                self.assertEqual([s['component'] for s in steps], MEMBERS)
                self.assertEqual([s['action'] for s in steps], [action] * 3)
                for step in steps:
                    self.assertEqual(step['command'][-2:], [step['component'], action])
        self.assertFalse(self.root.exists())

    def test_group_is_listed_in_ai_category_and_has_action_completion(self):
        result = self.cli('list', '--category', 'ai-agent', '--json')
        self.assertEqual({item['name'] for item in json.loads(result.stdout)}, {'ai-agent', *MEMBERS})
        self.assertIn('ai-agent\t智能\tai-agent:', self.cli('--complete', 'component-groups').stdout)
        self.assertEqual(set(self.cli('--complete', 'actions', 'ai-agent').stdout.splitlines()),
                         {'list', 'install', 'update', 'upgrade', 'check'})
        self.assertNotIn('<target>', self.cli('ai-agent', '--help').stdout)
        for args in [('install', 'codex'), ('upgrade', '--migrate-v1'), ('install', '--unknown')]:
            self.assertNotEqual(self.cli('ai-agent', *args).returncode, 0)
        self.assertFalse(self.root.exists())

    def fake_members(self, fail=None):
        self.root.mkdir()
        script = '''import os,sys,pathlib
root=pathlib.Path(os.environ['SOFTWARE_HOME'])
with (root/'calls').open('a') as out: out.write(sys.argv[1]+':'+sys.argv[3]+'\\n')
raise SystemExit(7 if sys.argv[1]==sys.argv[2] else 0)
'''
        for name in MEMBERS:
            # engine appends the action after the declared argv.
            self.specs[name]['entrypoint'] = [sys.executable, '-c', script, name, fail or '-']

    def run_group(self, action):
        steps = plan(self.specs, 'ai-agent', action, [], REPO, self.root, 'macos')
        with contextlib.redirect_stdout(io.StringIO()), patch('os.geteuid', return_value=1000):
            return execute(steps, REPO, self.root, 'macos')

    def calls(self):
        return (self.root / 'calls').read_text().splitlines()

    def test_upgrade_executes_all_members_once_under_one_run(self):
        self.fake_members()
        self.assertEqual(self.run_group('upgrade'), 0)
        self.assertEqual(self.calls(), [name + ':upgrade' for name in MEMBERS])
        records = list((self.root / 'data/workbench/runs').glob('*.json'))
        self.assertEqual(len(records), 1)
        self.assertEqual(json.loads(records[0].read_text())['status'], 'ok')

    def test_install_stops_on_member_failure_and_records_failure(self):
        self.fake_members(fail='opencode')
        self.assertEqual(self.run_group('install'), 7)
        self.assertEqual(self.calls(), ['claude-code:install', 'opencode:install'])
        record = next((self.root / 'data/workbench/runs').glob('*.json'))
        self.assertEqual(json.loads(record.read_text())['status'], 'failed')

    def test_check_continues_after_failure_and_checks_all_members(self):
        self.fake_members(fail='opencode')
        self.assertEqual(self.run_group('check'), 7)
        self.assertEqual(self.calls(), [name + ':check' for name in MEMBERS])
        self.assertFalse((self.root / 'data').exists())

    def test_shared_member_dependency_is_planned_once(self):
        for name in MEMBERS:
            self.specs[name]['requires'] = ['node']
        steps = plan(self.specs, 'ai-agent', 'upgrade', [], REPO, self.root, 'macos')
        self.assertEqual([(s['component'], s['action']) for s in steps],
                         [('node', 'install'), *[(name, 'upgrade') for name in MEMBERS]])

    def test_invalid_members_and_unsupported_actions_fail_during_discovery(self):
        folder = self.root / 'extensions/test-group'
        folder.mkdir(parents=True)
        for members, action in (([], 'install'), (['codex', 'codex'], 'install'),
                                (['missing'], 'install'), (['ai-agent'], 'install'),
                                (['self-update'], 'install'), (['codex'], 'restart')):
            with self.subTest(members=members, action=action):
                (folder / 'component.toml').write_text(
                    'schema = 1\nname = "test-group"\ndescription = "Test group"\n'
                    'kind = "group"\ncategory = "ai-agent"\nplatforms = ["macos"]\n'
                    'members = ' + json.dumps(members) + '\n[actions.' + action + ']\ndescription = "Test"\n')
                with self.assertRaises(RuntimeError):
                    discover(REPO, self.root)


if __name__ == '__main__':
    unittest.main()
