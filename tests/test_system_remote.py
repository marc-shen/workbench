"""Remote system workflows defer local networking work without losing failures."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'lib'))
from workbench import engine
from workbench.cli import workflow
from workbench.registry import discover


class RemoteSystemTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'Software'
        self.components = discover(REPO, self.root)

    def test_ssh_system_plan_defers_local_tasks_and_really_updates_subscription(self):
        with patch.dict(os.environ, SSH_CONNECTION='test'):
            steps = workflow(self.components, 'upgrade', [], REPO, self.root, 'steamdeck')
            direct = engine.plan(self.components, 'tailscale', 'upgrade', [], REPO, self.root, 'steamdeck')
        deferred = {(s['component'], s['action']) for s in steps if s.get('deferred_reason')}
        self.assertEqual(deferred, {('mihomo', 'apply')})
        update = next(s for s in steps if s['component'] == 'mihomo' and s['action'] == 'upgrade')
        self.assertEqual(update['command'][-2:], ['upgrade', 'subscription'])
        self.assertNotIn('deferred_reason', update)
        self.assertFalse(any(s.get('deferred_reason') for s in direct))
        self.assertFalse(self.root.exists())

    def test_local_and_other_platform_workflows_keep_their_actions(self):
        with patch.dict(os.environ, {}, clear=True):
            steps = workflow(self.components, 'upgrade', [], REPO, self.root, 'steamdeck')
            self.assertFalse(any(s.get('deferred_reason') for s in steps))
        with patch.dict(os.environ, SSH_CONNECTION='test'):
            steps = workflow(self.components, 'upgrade', [], REPO, self.root, 'macos')
            self.assertFalse(any(s.get('deferred_reason') for s in steps))

    def test_public_json_plan_exposes_pending_tasks_without_writes(self):
        result = subprocess.run([sys.executable, REPO / 'bin/workbench', '--prefix', self.root,
                                 '--platform', 'steamdeck', 'system', 'upgrade', '--all', '--plan', '--json'],
                                env=dict(os.environ, SSH_CONNECTION='test'), capture_output=True, text=True, check=True)
        steps = json.loads(result.stdout)['steps']
        self.assertTrue(any(s.get('manual_command') == ['wb', 'mihomo', 'apply'] for s in steps))
        self.assertFalse(self.root.exists())

    def step(self, component, action, code=0):
        return dict(component=component, action=action,
                    command=[sys.executable, '-c', f'import sys; sys.exit({code})'])

    def deferred(self):
        step = self.step('tailscale', 'upgrade', 99)
        step.update(deferred_reason='Run in local Konsole', manual_command=['wb', 'tailscale', 'upgrade'])
        return step

    def execute(self, steps):
        output = io.StringIO()
        with patch.object(engine.os, 'geteuid', return_value=1000), redirect_stdout(output):
            code = engine.execute(steps, REPO, self.root, 'steamdeck')
        record = json.loads(next((self.root / 'data/workbench/runs').glob('*.json')).read_text())
        return code, record, output.getvalue()

    def test_deferred_step_never_runs_and_remaining_steps_finish_as_pending(self):
        marker = self.root / 'completed'
        last = self.step('final', 'upgrade')
        last['command'] = [sys.executable, '-c', 'from pathlib import Path; Path(' + repr(str(marker)) + ').touch()']
        code, record, output = self.execute([self.deferred(), self.step('tailscale', 'check', 2), last])
        self.assertEqual(code, 2)
        self.assertTrue(marker.exists())
        self.assertEqual(record['status'], 'pending')
        self.assertEqual([s['status'] for s in record['steps']], ['deferred', 'pending', 'ok'])
        self.assertNotIn('returncode', record['steps'][0])
        self.assertIn('[DEFER]', output)
        self.assertNotIn('[DONE]', output)
        self.assertIn('wb tailscale upgrade', output)
        self.assertIn('[DEFER]', Path(record['log']).read_text())

    def test_real_failure_still_stops_later_steps(self):
        code, record, _ = self.execute([self.deferred(), self.step('broken', 'upgrade', 7), self.step('last', 'upgrade')])
        self.assertEqual(code, 7)
        self.assertEqual(record['status'], 'failed')
        self.assertEqual(len(record['steps']), 2)

    def test_pending_restart_preserves_deck_local_instructions(self):
        code, record, output = self.execute([self.deferred(), self.step('crossdesk', 'upgrade', 2),
                                             self.step('ollama', 'upgrade'), self.step('crossdesk', 'check', 2)])
        self.assertEqual(code, 2)
        self.assertEqual([step['status'] for step in record['steps']], ['deferred', 'pending', 'ok', 'pending'])
        self.assertIn('wb tailscale upgrade', output)
        self.assertIn('待重启或核实运行版本', output)

    def test_unrelated_pending_check_still_stops(self):
        code, record, _ = self.execute([self.deferred(), self.step('unrelated', 'check', 2), self.step('last', 'upgrade')])
        self.assertEqual(code, 2)
        self.assertEqual(len(record['steps']), 2)
        self.assertEqual(record['steps'][-1]['status'], 'pending')

    def test_pending_step_is_not_recorded_as_a_failure(self):
        code, record, _ = self.execute([self.step('setup', 'upgrade'), self.step('network', 'check', 2),
                                        self.step('last', 'upgrade')])
        self.assertEqual(code, 2)
        self.assertEqual(record['status'], 'pending')
        self.assertEqual([s['status'] for s in record['steps']], ['ok', 'pending'])


if __name__ == '__main__':
    unittest.main()
