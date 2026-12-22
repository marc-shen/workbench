import ipaddress
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import macos_lan as lan
import macos_network as mac
import macos_mihomo_recovery as recovery


def network(addr, gateway=None, name='en0'):
    ip = ipaddress.ip_interface(addr)
    return lan.Links(((name, ip),), ((name, gateway, ip.version),) if gateway else ())


CAMERA = network('192.168.1.2/24', '192.168.1.1')
HOME = network('192.168.131.105/19', '192.168.128.1')


class LanTests(unittest.TestCase):
    def test_launchd_throttling_does_not_kill_watcher(self):
        with patch.object(lan.sp, 'run', side_effect=lan.sp.TimeoutExpired('launchctl', 2)) as run:
            lan.request_check()
            self.assertNotIn('-k', run.call_args.args[0])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = self.replace(lan.time, 'time', return_value=1000)
        self.snap = self.replace(lan, 'snapshot', return_value=CAMERA)
        self.online = self.replace(recovery, 'online', return_value=False)

    def replace(self, obj, attr, **kwargs):
        p = patch.object(obj, attr, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def settle(self, links=CAMERA, command=None):
        self.snap.return_value = links
        _, token = lan.observe(self.root, command=command)
        self.clock.return_value += lan.SETTLE
        return token

    def test_camera_dhcp_and_backoff_then_reconnect_same_wifi(self):
        self.assertIsNone(lan.maintenance(self.root))
        self.online.assert_not_called()
        self.clock.return_value += 12
        for count, delay in enumerate((60, 120, 300, 300), 1):
            self.assertIsNone(lan.maintenance(self.root))
            self.clock.return_value += delay - 1
            self.assertIsNone(lan.maintenance(self.root))
            self.assertEqual(self.online.call_count, count)
            self.clock.return_value += 1
        self.online.return_value = True
        token, resumed = lan.maintenance(self.root)
        self.assertTrue(resumed)
        self.assertEqual(lan.maintenance(self.root), (token, False))
        self.assertIsNone(lan.paused(self.root))
        self.assertEqual(self.online.call_count, 5)

    def test_subscription_waits_for_current_network_only(self):
        old = self.settle()
        lan.record(self.root, old, 'online')
        self.snap.return_value = HOME
        def tick(seconds):
            self.clock.return_value += seconds
            if self.clock.return_value >= 1000 + 2 * lan.SETTLE:
                lan.maintenance(self.root)
        self.online.return_value = True
        with patch.object(lan.time, 'sleep', side_effect=tick) as sleep, patch.object(lan, 'request_check') as kick:
            self.assertIsNone(lan.subscription_pause(self.root))
            self.assertEqual(sleep.call_count, lan.SETTLE)
            self.assertFalse(lan.current(self.root, old))
            self.assertIsNone(lan.subscription_pause(self.root))
            self.assertEqual(sleep.call_count, lan.SETTLE)
            kick.assert_not_called()

    def test_subscription_respects_offline_backoff_portal_and_privacy(self):
        with patch.object(lan.time, 'sleep') as sleep, patch.object(lan, 'request_check') as kick:
            token = self.settle()
            lan.record(self.root, token, 'unconfirmed', 1)
            self.assertTrue(lan.subscription_pause(self.root))
            self.settle(lan.Links(CAMERA.addresses, CAMERA.routes, True))
            self.assertTrue(lan.subscription_pause(self.root))
            self.settle(lan.Links((), ()))
            self.assertTrue(lan.subscription_pause(self.root))
            self.settle(command='on')
            self.assertEqual(lan.subscription_pause(self.root), lan.PRIVATE)
            sleep.assert_not_called()
            kick.assert_not_called()

    def test_subscription_timeout_requests_one_check_and_stays_paused(self):
        self.settle()
        def tick(seconds):
            self.clock.return_value += seconds
        with patch.object(lan.time, 'sleep', side_effect=tick), patch.object(lan, 'request_check') as kick, \
                patch.object(lan.time, 'monotonic', side_effect=lambda: self.clock.return_value):
            self.assertTrue(lan.subscription_pause(self.root))
            self.assertEqual(self.clock.return_value, 1000 + lan.SETTLE + 30)
            kick.assert_called_once_with()

    def test_no_gateway_portal_or_link_local_skip_probes(self):
        for values in (network('169.254.3.5/16'), network('192.168.1.2/24'), lan.Links((), ()),
                       lan.Links(CAMERA.addresses, CAMERA.routes, True)):
            self.settle(values)
            self.assertIsNone(lan.maintenance(self.root))
            self.assertTrue(lan.paused(self.root))
        self.online.assert_not_called()

    def test_private_blocks_all_maintenance_and_no_raw_network_identity(self):
        self.settle(command='on')
        self.assertIsNone(lan.maintenance(self.root))
        self.assertTrue(lan.private(self.root))
        self.assertEqual(recovery.recover(self.root), 'paused')
        with patch.object(mac, 'load_optional') as subscription, patch.object(mac, 'run') as run:
            with self.assertRaises(RuntimeError):
                mac.refresh(self.root, True)
            self.assertFalse(mac.expose_dashboard(self.root))
            subscription.assert_not_called()
            run.assert_not_called()
        self.online.assert_not_called()
        for path in lan.folder(self.root).glob('*.json'):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn('192.168.', path.read_text())

    def test_ambiguous_change_keeps_private_until_explicit_off(self):
        self.settle(command='on')
        for values in (lan.Links((), ()), network('192.168.1.4/24','192.168.1.1'),
                       network('192.168.1.4/24','192.168.1.254'), network('10.0.0.12/24','10.0.0.1','en4')):
            self.settle(values)
            self.assertIsNone(lan.maintenance(self.root))
            self.assertTrue(lan.private(self.root))
        self.online.assert_not_called()
        self.settle(command='off')
        self.assertFalse(lan.private(self.root))

    def test_distinct_network_resumes_only_after_settling(self):
        self.settle(command='on')
        self.snap.return_value = HOME
        self.online.return_value = True
        self.assertIsNone(lan.maintenance(self.root))
        self.online.assert_not_called()
        self.clock.return_value += 12
        self.assertTrue(lan.maintenance(self.root)[1])
        self.assertFalse(lan.private(self.root))

    def test_stale_probe_cannot_mark_another_network_online(self):
        token = self.settle()
        def roam(*args):
            self.snap.return_value = HOME
            lan.observe(self.root)
            self.snap.return_value = CAMERA
            lan.observe(self.root)
            return True
        self.online.side_effect = roam
        self.assertIsNone(lan.maintenance(self.root))
        self.assertFalse(lan.current(self.root, token))
        self.assertTrue(lan.paused(self.root))

    def test_secondary_ethernet_and_ipv6(self):
        ethernet = network('2001:db8::2/64', 'fe80::1%en4', 'en4')
        both = lan.Links(CAMERA.addresses + ethernet.addresses, CAMERA.routes + ethernet.routes)
        self.settle(both)
        self.online.side_effect = [False, True]
        self.assertTrue(lan.maintenance(self.root)[1])
        self.online.assert_called_with('en4', 6)

    def test_route_overlap_detects_tailscale_and_never_contacts_device(self):
        with patch.object(lan, 'read', return_value=' interface: utun6') as read:
            self.assertIn('冲突', lan.route_status(CAMERA, '192.168.1.1'))
            self.assertIn('不在当前直连', lan.route_status(HOME, '192.168.1.1'))
            read.return_value = ' interface: en0'
            self.assertIn('本地直连', lan.route_status(CAMERA, '192.168.1.1'))
            self.assertEqual(read.call_args.args[:3], ('/sbin/route', '-n', 'get'))

    def test_parser_skips_tunnel_defaults_and_secondary_priorities(self):
        interfaces = ('en0: flags=8863<UP,RUNNING> mtu 1500\n\tinet 192.168.1.2 netmask 0xffffff00\n'
                      'utun6: flags=1<UP>\n\tinet 100.64.1.1 netmask 0xffffffff\n'
                      'en4: flags=1<UP>\n\tinet6 2001:db8::1 prefixlen 64\n')
        links = lan.parse_links(interfaces, [(4, 'default 192.168.1.1 UGScIg en0\ndefault link#1 UG utun6'),
                                             (6, 'default fe80::1%en4 UG en4')])
        self.assertEqual(links.routes, (('en4', 'fe80::1%en4', 6), CAMERA.routes[0]))
        self.assertEqual(len(links.addresses), 2)

    def test_private_mode_interrupts_recovery_before_cache_flush(self):
        token = self.settle()
        config = self.root / 'config/mihomo/config.yaml'
        config.parent.mkdir(parents=True)
        config.touch()
        def transfer():
            lan.observe(self.root, command='on')
            return False
        with patch.object(recovery, 'managed', return_value=True), patch.object(recovery, 'API') as api, \
             patch.object(recovery, 'web_ok', side_effect=transfer):
            recovery.recover(self.root, automatic=True, token=token, resumed=True)
            api.return_value.request.assert_not_called()
            self.online.assert_not_called()
