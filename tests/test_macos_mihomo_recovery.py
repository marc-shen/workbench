from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import macos_mihomo_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'config/mihomo/config.yaml'
        self.config.parent.mkdir(parents=True)
        self.saved = json.dumps({'mode': 'direct', 'tun': {'enable': False, 'device': 'utun1024'},
                                 'profile': {'store-selected': True}, 'external-controller': '127.0.0.1:9090',
                                 'rules': ['MATCH,DIRECT']})
        self.config.write_text(self.saved)
        self.log = self.root / 'logs/mihomo.log'
        self.log.parent.mkdir()
        self.now = int(time.time())
        self.lost = self.line(-50, '[TUN] default interface lost by monitor')
        self.restored = self.line(-40, '[TUN] default interface changed by monitor, => en0')
        self.errors = ''.join(self.line(i, '[TCP] dial proxy i/o timeout', 'warning') for i in range(-15, -9))
        self.log.write_text(self.lost + self.restored + self.errors)
        self.link = ('en0', '192.168.1.2', '192.168.1.1')
        self.live = {'mode': 'rule', 'tun': {'enable': True, 'device': 'utun1024'}}
        self.api = self.patch('API').return_value
        self.api.request.return_value = self.live
        self.uplink = self.patch('uplink', return_value=self.link)
        self.online = self.patch('online', return_value=True)
        self.web = self.patch('web_ok', return_value=False)

    def patch(self, name, **kwargs):
        patch = mock.patch.object(recovery, name, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()

    def line(self, offset, message, level='info'):
        stamp = datetime.fromtimestamp(self.now + offset, timezone.utc).isoformat()
        return f'time="{stamp}" level={level} msg="{message}"\n'

    def mutations(self):
        return [call.args[:2] for call in self.api.request.call_args_list if call.args[0] != 'GET']

    def test_switch_requires_recent_sustained_failures_after_dhcp(self):
        self.assertEqual(recovery.stalled_after_switch(self.log, self.now), 'en0')
        self.assertIsNone(recovery.stalled_after_switch(self.log, self.now + 181))
        for content in (self.restored + self.errors, self.lost + self.errors + self.restored,
                        self.lost + self.restored + self.errors + self.lost,
                        self.lost + self.restored + self.errors + self.line(-6, 'Start initial configuration'),
                        self.lost + self.restored + self.line(-10, '[TCP] i/o timeout', 'warning') * 80,
                        self.lost + self.restored + self.errors.replace('warning', 'info')):
            self.log.write_text(content)
            self.assertEqual(recovery.recover(self.root, automatic=True), 'skipped')
        self.web.assert_not_called()
        self.api.request.assert_not_called()

    def test_healthy_manual_check_never_flushes(self):
        self.log.unlink()
        self.web.return_value = True
        self.assertEqual(recovery.recover(self.root), 'healthy')
        self.assertEqual(self.mutations(), [])
        self.online.assert_not_called()

    def test_unreachable_physical_uplink_never_flushes(self):
        self.online.return_value = False
        self.assertEqual(recovery.recover(self.root, automatic=True), 'offline')
        self.assertEqual(self.mutations(), [])

    def test_pending_direct_and_tun_off_are_left_alone(self):
        pending = self.config.with_name(recovery.PENDING)
        pending.touch()
        self.assertEqual(recovery.recover(self.root), 'skipped')
        pending.unlink()
        for state in ({'mode': 'direct', 'tun': self.live['tun']}, {'mode': 'rule', 'tun': {'enable': False}}):
            self.api.request.return_value = state
            self.assertEqual(recovery.recover(self.root), 'skipped')
        self.web.assert_not_called()
        self.assertEqual(self.mutations(), [])

    def test_dhcp_lease_change_during_probes_aborts(self):
        self.uplink.side_effect = [self.link, ('en0', '192.168.2.2', '192.168.2.1')]
        self.assertEqual(recovery.recover(self.root), 'unstable')
        self.assertEqual(self.mutations(), [])

    def test_cache_flush_success_stops_and_rate_limits(self):
        self.web.side_effect = [False, True]
        self.assertEqual(recovery.recover(self.root, automatic=True), 'flushed')
        self.assertEqual(recovery.recover(self.root, automatic=True), 'skipped')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush')])

    def test_another_switch_in_cooldown_rechecks_web_without_repair(self):
        self.web.side_effect = [False, True, False, True]
        self.assertEqual(recovery.recover(self.root, automatic=True), 'flushed')
        self.assertEqual(recovery.recover(self.root, automatic=True, resumed=True), 'cooling')
        self.assertEqual(recovery.recover(self.root, automatic=True, resumed=True), 'healthy')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush')])

    def test_mode_change_or_offline_after_flush_prevents_reload(self):
        self.api.request.side_effect = [self.live, self.live, None, {'mode': 'direct'}]
        self.assertEqual(recovery.recover(self.root), 'unstable')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush')])
        self.api.request.reset_mock(side_effect=True)
        self.online.side_effect = [True, False]
        self.assertEqual(recovery.recover(self.root), 'unstable')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush')])

    def test_reload_preserves_live_choices_and_leaves_disk_alone(self):
        self.web.side_effect = [False, False, True]
        self.assertEqual(recovery.recover(self.root, automatic=True), 'reloaded')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush'), ('PUT', '/configs?force=true')])
        payload = self.api.request.call_args_list[-2].args[2]['payload']
        self.assertEqual(json.loads(payload), {**json.loads(self.saved), **self.live})
        self.assertEqual(self.config.read_text(), self.saved)

    def test_bad_yaml_never_reloaded(self):
        self.config.write_text('bad: [')
        self.assertEqual(recovery.recover(self.root), 'invalid')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush')])

    def test_upstream_failure_stops_after_single_reload(self):
        self.assertEqual(recovery.recover(self.root, automatic=True), 'failed')
        self.assertEqual(recovery.recover(self.root, automatic=True), 'skipped')
        self.assertEqual(self.mutations(), [('POST', '/cache/dns/flush'), ('PUT', '/configs?force=true')])

    def test_agent_does_not_log_private_error_details(self):
        self.api.request.side_effect = OSError('secret token')
        with mock.patch('sys.stdout', new_callable=io.StringIO) as out:
            recovery.monitor(self.root)
        self.assertIn('OSError', out.getvalue())
        self.assertNotIn('secret', out.getvalue())
