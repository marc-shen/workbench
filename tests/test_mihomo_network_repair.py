import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / 'libexec'), str(REPO / 'lib')]
import yaml
from mihomo_dns import repair_network_settings, repair_linux_tun
import mihomo_network_repair as repair
from workbench import builtin


def fixture():
    return {'mode': 'rule', 'tun': {'enable': True, 'exclude-interface': ['tailscale0']},
            'proxies': [{'name': 'node', 'type': 'socks5', 'server': 'example.com', 'port': 1080}],
            'proxy-groups': [{'name': '🚀 Main', 'type': 'select', 'proxies': ['node']}],
            'rules': ['MATCH,🚀 Main'], 'sniffer': {'override-destination': False,
                'skip-domain': ['private.test'], 'sniff': {'TLS': {'ports': [443], 'override-destination': False}}},
            'dns': {'nameserver': ['172.16.213.102', 'https://custom.example/dns-query'],
                    'nameserver-policy': {'+.corp.example': '10.0.0.53'}}}


class NetworkRepairTests(unittest.TestCase):
    def test_linux_tun_captures_ipv6_without_enabling_tun_or_changing_dns_preference(self):
        config = fixture()
        config['ipv6'] = False
        config['tun'].update(enable=False, **{'auto-route': True, 'route-exclude-address': ['10.0.0.0/8']})
        config['dns']['ipv6'] = False
        repair_linux_tun(config)
        self.assertTrue(config['ipv6'])
        self.assertFalse(config['tun']['enable'])
        self.assertFalse(config['dns']['ipv6'])
        self.assertEqual(config['tun']['inet6-address'], ['fdfe:dcba:9876::1/126'])
        for excluded in ('10.0.0.0/8', 'fc00::/7', 'fe80::/10', 'fd7a:115c:a1e0::/48'):
            self.assertIn(excluded, config['tun']['route-exclude-address'])
        again = copy.deepcopy(config)
        repair_linux_tun(config)
        self.assertEqual(config, again)

    def test_linux_tun_does_not_enable_automatic_routing_for_proxy_only_config(self):
        config = fixture()
        original = copy.deepcopy(config)
        repair_linux_tun(config)
        self.assertEqual(config, original)

    def test_sniffed_domain_replaces_poisoned_ip_and_requested_resolvers_persist(self):
        config = fixture()
        old = copy.deepcopy(config)
        repair_network_settings(config)
        self.assertTrue(config['sniffer']['override-destination'])
        self.assertTrue(config['sniffer']['sniff']['TLS']['override-destination'])
        self.assertTrue(config['sniffer']['sniff']['QUIC']['override-destination'])
        self.assertEqual(config['sniffer']['skip-domain'], ['private.test'])
        self.assertEqual(config['dns']['nameserver'].count('172.16.213.102'), 1)
        self.assertEqual(config['dns']['nameserver'].count('8.8.8.8'), 1)
        self.assertIn('https://custom.example/dns-query', config['dns']['nameserver'])
        self.assertEqual(config['dns']['nameserver-policy']['+.corp.example'], '10.0.0.53')
        self.assertTrue(all(x.endswith('#🚀 Main') for x in config['dns']['nameserver-policy']['+.openai.com']))
        self.assertEqual(config['dns']['nameserver-policy']['+.openai.com'],
                         ['https://cloudflare-dns.com/dns-query#🚀 Main',
                          'https://dns.google/dns-query#🚀 Main'])
        for key in ('mode', 'tun', 'proxies', 'proxy-groups', 'rules'):
            self.assertEqual(config[key], old[key])
        again = copy.deepcopy(config)
        repair_network_settings(config)
        self.assertEqual(config, again)

    def test_standby_without_subscription_is_unchanged(self):
        config = {'mode': 'direct', 'tun': {'enable': False}, 'dns': {'enable': False}}
        original = copy.deepcopy(config)
        repair_network_settings(config)
        self.assertEqual(config, original)

    def test_dns_prefers_shared_upstream_over_larger_game_selector(self):
        config = fixture()
        config['proxy-groups'] += [
            {'name': 'games', 'type': 'select', 'proxies': ['DIRECT', 'node', '🚀 Main']},
            {'name': 'ai', 'type': 'select', 'proxies': ['🚀 Main', 'node']},
        ]
        repair_network_settings(config)
        self.assertTrue(config['dns']['nameserver-policy']['+.github.com'][0].endswith('#🚀 Main'))

    def test_existing_config_is_backed_up_and_inactive_service_is_not_started(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'config/mihomo/config.yaml'
            path.parent.mkdir(parents=True)
            original = yaml.safe_dump(fixture()).encode()
            path.write_bytes(original)
            with patch.object(repair.sys, 'platform', 'linux'), patch.object(repair.sp, 'run'), \
                    patch.object(repair, 'service_active', return_value=False), patch.object(repair, 'restart') as restart:
                repair.repair(root)
            restart.assert_not_called()
            self.assertTrue(yaml.safe_load(path.read_text())['sniffer']['override-destination'])
            self.assertEqual(next((root / 'backups').glob('*/config.yaml')).read_bytes(), original)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_failed_live_reload_restores_original_file_and_restarts_previous_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'config/mihomo/config.yaml'
            path.parent.mkdir(parents=True)
            original = yaml.safe_dump(fixture()).encode()
            path.write_bytes(original)
            with patch.object(repair.sys, 'platform', 'linux'), patch.object(repair.sp, 'run'), \
                    patch.object(repair, 'service_active', return_value=True), \
                    patch.object(repair, 'restart') as restart, \
                    patch.object(repair, 'wait_ready', side_effect=RuntimeError('not ready')):
                with self.assertRaisesRegex(RuntimeError, 'restored'):
                    repair.repair(root)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(restart.call_count, 2)

    def test_validation_failure_does_not_touch_live_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'config/mihomo/config.yaml'
            path.parent.mkdir(parents=True)
            original = yaml.safe_dump(fixture()).encode()
            path.write_bytes(original)
            with patch.object(repair.sys, 'platform', 'linux'), \
                    patch.object(repair.sp, 'run', side_effect=subprocess.CalledProcessError(1, ['mihomo'])), \
                    patch.object(repair, 'restart') as restart:
                with self.assertRaises(subprocess.CalledProcessError):
                    repair.repair(root)
            self.assertEqual(path.read_bytes(), original)
            restart.assert_not_called()

    def test_public_network_repair_dispatch_and_fedora_plan(self):
        for system in ('steamdeck', 'fedora'):
            with patch.object(builtin, 'detect', return_value=system), patch.object(builtin, 'backend', return_value=0) as backend:
                self.assertEqual(builtin.main('mihomo', ['fix', 'network']), 0)
                backend.assert_called_once_with('mihomo_network_repair.py', '--prefix', builtin.ROOT)
        result = subprocess.run([sys.executable, REPO / 'bin/workbench', '--platform', 'fedora',
                                 'mihomo', 'fix', 'network', '--plan', '--json'], capture_output=True, text=True, check=True)
        self.assertEqual(len(json.loads(result.stdout)['steps']), 1)
