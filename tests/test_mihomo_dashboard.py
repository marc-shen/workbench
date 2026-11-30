import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
from mihomo_dashboard import publish_dns


class DashboardTests(unittest.TestCase):
    def test_snapshot_excludes_secrets_and_tracks_mode_and_known_resolvers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ui = root / 'apps/metacubexd/current'
            ui.mkdir(parents=True)
            (ui / 'index.html').touch()
            config = {'secret': 'controller-secret', 'proxies': [{'password': 'node-secret'}],
                      'dns': {'enable': True, 'enhanced-mode': 'redir-host',
                              'nameserver': ['https://secret@dns.example/query?token=private',
                                             'https://cloudflare-dns.com/dns-query', '172.16.213.102']}}
            publish_dns(root, config)
            path = ui / 'workbench-dns.json'
            self.assertEqual(json.loads(path.read_text()), {'schema': 1, 'source': 'saved-config',
                'dns': {'enable': True, 'enhanced-mode': 'redir-host',
                        'nameserver':['https://cloudflare-dns.com/dns-query','172.16.213.102'],
                        'nameserver-hidden-count':1}})
            config['dns']['enhanced-mode'] = 'fake-ip'
            publish_dns(root, config)
            self.assertEqual(json.loads(path.read_text())['dns']['enhanced-mode'], 'fake-ip')
            publish_dns(root, {'dns': {'enable': False}})
            self.assertFalse(json.loads(path.read_text())['dns']['enable'])

    def test_no_dashboard_does_not_create_public_files(self):
        with tempfile.TemporaryDirectory() as directory:
            publish_dns(Path(directory), {'dns': {'enable': True}})
            self.assertEqual(list(Path(directory).iterdir()), [])
