import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import yaml
import macos_network as mac
import mihomo_magicdns as magic
import network_diagnostics


class InterfaceTests(unittest.TestCase):
    def test_mac_requires_route_and_matching_tailscale_address(self):
        for dev, ip, expected in [('utun42', '100.70.1.2', 'utun42'), ('en0', '100.70.1.2', None),
                                  ('utun1024', '100.70.1.2', None), ('utun5', '100.70.1.3', None),
                                  ('utun2', '192.168.0.1', None)]:
            with self.subTest(dev=dev, ip=ip), patch.object(magic, 'output', side_effect=[
                    f'  interface: {dev}\n', f'\tinet {ip} --> {ip} netmask 0xffffffff\n']):
                self.assertEqual(magic.mac_interface(['100.70.1.2']), expected)
        with patch.object(magic, 'output', side_effect=OSError):
            self.assertIsNone(magic.mac_interface([]))

    def test_deck_prefers_tailnet_route_and_keeps_exclusions(self):
        for dev, src, want in [('tailscale3', '100.100.2.3', 'tailscale3'),
                               ('wlan0', '192.168.1.2', 'tailscale0'),
                               ('mihomo-tun', '100.100.1.2', 'tailscale0')]:
            config = {'dns': {'enable': True}, 'tun': {'exclude-interface': ['tailscale0']}}
            with patch.object(magic, 'output', return_value=json.dumps([{'dev': dev, 'prefsrc': src}])):
                magic.configure_deck(config)
                magic.configure_deck(config)
            self.assertEqual(config['dns']['nameserver-policy']['+.ts.net'], 'udp://100.100.100.100:53#'+want)
            self.assertEqual(config['tun']['exclude-interface'].count(want), 1)
            self.assertIn('tailscale0', config['tun']['exclude-interface'])

    def test_pending_no_dns_and_missing_interface(self):
        config = {'dns': {'enable': False}}
        original = copy.deepcopy(config)
        magic.configure_deck(config)
        self.assertFalse(magic.configure(config, None))
        self.assertEqual(config, original)
        config['dns']['enable'] = True
        self.assertTrue(magic.configure(config, None))
        self.assertEqual(config['dns']['nameserver-policy']['+.ts.net'], 'rcode://refused')
        self.assertFalse(magic.configure(config, None))

    def test_background_sync_rotation_idempotence_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/'config.yaml'
            mac.dump_yaml(path, {'external-controller': '127.0.0.1:9090',
                                 'mode': 'rule', 'tun': {'enable': True},
                                 'dns': {'enable': True, 'nameserver-policy': {
                                     '+.ts.net': 'udp://100.100.100.100:53#utun3',
                                     '+.internal': '10.0.0.2'}}})
            live = {'mode': 'direct', 'tun': {'enable': False}}
            with patch.object(mac, 'api', return_value=live) as api:
                mac.sync_tailnet(root, path, [], 'utun6')
                mac.sync_tailnet(root, path, [], 'utun6')
                self.assertEqual(api.call_count, 2)
                disk = yaml.safe_load(path.read_text())
                self.assertEqual(json.loads(api.call_args.args[-1]['payload']), disk)
                self.assertEqual(disk['mode'], 'direct')
                self.assertFalse(disk['tun']['enable'])
                self.assertEqual(disk['dns']['nameserver-policy'], {
                    '+.ts.net': 'udp://100.100.100.100:53#utun6', '+.internal': '10.0.0.2'})
            with patch.object(mac, 'api', side_effect=[live, OSError(), None]) as api:
                with self.assertRaises(RuntimeError):
                    mac.sync_tailnet(root, path, [], 'utun8')
                self.assertEqual(json.loads(api.call_args.args[-1]['payload']), disk)
                self.assertEqual(yaml.safe_load(path.read_text()), disk)


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.name = 'node.example.ts.net'
        self.ip = '100.70.1.2'
        self.status = {'BackendState': 'Running', 'CurrentTailnet': {
            'MagicDNSEnabled': True, 'MagicDNSSuffix': 'example.ts.net'},
            'Peer': {'other': {'DNSName': 'another.shared.ts.net.', 'Online': True,
                               'TailscaleIPs': ['100.70.2.2']},
                     'peer': {'DNSName': self.name+'.', 'Online': True, 'TailscaleIPs': [self.ip]}}}
        self.cli = self.enterContext(patch.object(magic, 'output', return_value=json.dumps(self.status)))
        self.prefs = self.enterContext(patch.object(magic, 'preferences', return_value={'CorpDNS': False}))
        self.api = self.enterContext(patch.object(magic.API, 'request', return_value={
            'Status': 0, 'Answer': [{'type': 1, 'data': self.ip}]}))
        self.system = self.enterContext(patch.object(magic, 'system_addresses', return_value={self.ip}))

    def test_dns_off_still_checks_mihomo_and_full_name(self):
        self.assertEqual(magic.issues(['tailscale'], True), [])
        self.api.assert_called_once_with('GET', '/dns/query?name=node.example.ts.net&type=A', timeout=8)
        self.system.assert_called_once_with(self.name)
        self.system.reset_mock()
        self.assertEqual(magic.issues(['tailscale'], False), [])
        self.system.assert_not_called()

    def test_mac_query_retries_only_transient_errors(self):
        with patch.object(magic.sys, 'platform', 'darwin'), patch.object(magic.time, 'sleep') as sleep:
            self.api.side_effect = [ConnectionResetError(), self.api.return_value]
            self.assertEqual(magic.issues(['tailscale'], True), [])
            sleep.assert_called_once_with(1)
            self.api.reset_mock()
            self.api.side_effect = ConnectionRefusedError()
            self.assertIn('ConnectionRefusedError', magic.issues(['tailscale'], True)[0])
            self.assertEqual(self.api.call_count, 3)
            self.api.reset_mock()
            self.api.side_effect = [OSError(), {'Status': 3}]
            self.assertIn('不一致', magic.issues(['tailscale'], True)[0])
            self.assertEqual(self.api.call_count, 2)

    def test_dns_on_checks_short_name_even_without_tun(self):
        self.prefs.return_value = {'CorpDNS': True}
        self.system.side_effect = [{self.ip}, {'192.168.1.5'}]
        issues = magic.issues(['tailscale'], False)
        self.assertEqual(self.system.call_args_list, [call(self.name), call('node')])
        self.assertEqual(len(issues), 1)
        self.assertIn('短名', issues[0])

    def test_server_mode_does_not_assume_native_search_domains(self):
        self.prefs.return_value = {'CorpDNS': True}
        self.assertEqual(magic.issues(['tailscale'], True, native_dns=False), [])
        self.system.assert_called_once_with(self.name)

    def test_bad_answer_or_timeout_fails_despite_native_success(self):
        for reply in ({'Status': 3}, {'Status': 0, 'Answer': [{'type': 1, 'data': '100.70.1.3'}]}, None):
            self.api.return_value = reply
            self.assertIn('Mihomo', magic.issues(['tailscale'], True)[0])
        self.api.side_effect = TimeoutError()
        self.system.side_effect = subprocess.TimeoutExpired('resolve', 5)
        self.assertEqual(len(magic.issues(['tailscale'], True)), 2)

    def test_disabled_or_disconnected_skips_and_self_is_fallback(self):
        for state in ({'BackendState': 'Stopped'}, {'BackendState': 'Running',
                      'CurrentTailnet': {'MagicDNSEnabled': False}}):
            self.cli.return_value = json.dumps(state)
            self.assertEqual(magic.issues(['tailscale'], True), [])
        self.api.assert_not_called()
        self.status['Self'] = self.status.pop('Peer')['peer']
        self.assertEqual(magic.target(self.status), (self.name, self.ip))

    def test_deck_diagnostics_run_only_with_active_configuration(self):
        with patch('mihomo_network.state_path') as path, patch.object(network_diagnostics, 'dns_issues', side_effect=list), \
                patch.object(network_diagnostics, 'steam_tls_issues', return_value=[]), \
                patch.object(magic, 'issues', return_value=['MagicDNS failed']) as check:
            self.api.return_value = {'tun': {'enable': False}}
            path.return_value.read_text.return_value = '{"phase":"online"}'
            self.assertEqual(network_diagnostics.mihomo_issues(), ['MagicDNS failed'])
            check.assert_called_once_with(['/opt/tailscale/tailscale'], False)
            check.reset_mock()
            self.assertEqual(network_diagnostics.mihomo_issues(check_magicdns=False), [])
            path.return_value.read_text.return_value = '{"phase":"offline"}'
            self.assertEqual(network_diagnostics.mihomo_issues(), [])
            check.assert_not_called()
