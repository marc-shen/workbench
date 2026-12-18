import io
import ipaddress
import os
import json
import socket
import subprocess as sp
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import macos_lan as lan
import macos_route_report as routes
from workbench.ui import ANSI, Console, width


class RouteReportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path('/unused')
        self.links = lan.Links((('en3', ipaddress.ip_interface('192.168.131.105/19')),),
                               (('en3', '192.168.128.1', 4),))
        self.route = ('destination: 172.16.0.0\n mask: 255.240.0.0\n interface: utun8\n'
                      ' flags: <UP,DONE,CLONING,STATIC>\n recvpipe sendpipe ssthresh rtt rttvar hopcount mtu expire\n'
                      ' 0 0 0 0 0 0 1280 0\n')
        self.state = {'BackendState': 'Running', 'TailscaleIPs': ['100.100.1.2'], 'Peer': {
            'large': {'HostName': 'broad', 'PrimaryRoutes': ['172.16.0.0/12', '192.168.0.0/16']},
            'small': {'HostName': 'fedora', 'TailscaleIPs': ['100.100.3.3'],
                      'Online': True, 'PrimaryRoutes': ['172.16.85.0/24']}}}
        self.api = Mock()
        self.config = {'mode': 'rule', 'tun': {'device': 'utun101', 'enable': True,
                       'route-exclude-address': ['172.16.0.0/12', '192.168.0.0/16']}}
        self.active = []
        self.api.request.side_effect = lambda method, path, **kw: (
            self.config if path == '/configs' else {'connections': self.active})
        for name, value in [('API', self.api), ('macos_tailscale_mode.command', ['ts']),
                            ('mihomo_magicdns.mac_interface', 'utun8')]:
            p = patch('macos_route_report.' + name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def read(self, *cmd):
        if cmd[0] == '/usr/sbin/scutil':
            return RESOLVERS
        if cmd[0] == '/sbin/route':
            self.assertEqual(cmd[1:3], ('-n', 'get'))
            return self.route
        if cmd[0] == '/sbin/ifconfig':
            return ' inet 100.100.1.2 --> 100.100.1.2 netmask 0xffffffff'
        if cmd[0] == '/usr/sbin/networksetup':
            return 'Hardware Port: Wi-Fi\nDevice: en3\n'
        self.assertEqual(cmd, ('ts', 'status', '--json'))
        return json.dumps(self.state)

    def report(self, target='172.16.85.55'):
        return routes.report(self.root, self.links, target, self.read)

    def test_physical_gateway_tunnel_route_and_longest_peer_prefix_are_distinct(self):
        result = self.report()
        for detail in ['172.16.85.55', 'Wi-Fi (en3)', '192.168.128.0/19', '192.168.128.1',
                       '172.16.0.0/12', '255.240.0.0', 'MTU 1280', 'utun8', '100.100.1.2',
                       '未进入 Mihomo TUN', '命中排除网段', 'fedora', '100.100.3.3', '在线', '172.16.85.0/24']:
            self.assertIn(detail, result)
        self.assertNotIn('broad', result)
        self.api.request.assert_called_once_with('GET', '/configs', timeout=2)

    def test_local_route_wins_over_broad_remote_route(self):
        self.route = 'destination: 192.168.128.1\n interface: en3\n flags: <UP,HOST,DONE>'
        result = self.report('192.168.128.1')
        self.assertIn('Mac → Wi-Fi (en3) → 192.168.128.1', result)
        self.assertIn('192.168.128.1/32', result)
        self.assertIn('本次未采用', result)
        self.assertNotIn('冲突', result)

    def test_other_vpn_not_mistaken_for_tailscale(self):
        self.route = self.route.replace('utun8', 'utun7')
        result = self.report()
        self.assertIn('归属未确认', result)
        self.assertIn('未选择 Tailscale', result)
        self.assertNotIn('→ fedora', result)

    def test_local_prefix_overlap_warns_if_tunnel_selected(self):
        self.route = 'destination: 192.168.131.2\ninterface: utun8\nflags: <HOST>'
        self.assertIn('冲突', self.report('192.168.131.2'))

    def test_only_exact_matching_mihomo_connections_are_printed(self):
        self.route = 'destination: 8.0.0.0\nmask: 254.0.0.0\ngateway: 198.18.0.1\ninterface: utun101'
        self.active = [{'metadata': {'destinationIP': '8.8.4.4'}, 'chains': ['unrelated']}]
        self.assertIn('无法确定最终分流', self.report('8.8.8.8'))
        self.active.append({'metadata': {'destinationIP': '8.8.8.8', 'network': 'tcp', 'type': 'Tun',
                                          'destinationPort': '443', 'host': 'unrelated'},
                            'chains': ['node', 'group'], 'rule': 'RuleSet', 'rulePayload': 'custom'})
        result = self.report('8.8.8.8')
        self.assertIn('8.0.0.0/7', result)
        self.assertIn('RuleSet custom', result)
        self.assertIn('group → node', result)
        self.assertNotIn('unrelated', result)

    def test_no_route_and_missing_services_do_not_invent_a_path(self):
        self.route = ''
        self.state = {}
        self.api.request.side_effect = OSError('private error')
        result = self.report('2001:db8::1')
        self.assertIn('没有匹配路由', result)
        self.assertIn('无法读取本地控制器', result)
        self.assertNotIn('private error', result)
        self.assertNotIn('→', result)

    def test_scoped_ipv6_and_default(self):
        self.route = 'destination: fe80::%en3\nmask: ffff:ffff:ffff:ffff::\ninterface: en3'
        self.assertIn('fe80::/64', self.report('fe80::1%en3'))
        self.route = 'destination: default\ngateway: 192.168.128.1\ninterface: en3\nflags: <UP,GATEWAY>'
        result = self.report('203.0.113.1')
        self.assertIn('0.0.0.0/0', result)
        self.assertIn('→ 192.168.128.1 → 203.0.113.1', result)

    def test_target_accepts_ip_domain_and_idna_but_not_urls(self):
        with patch.object(lan, 'status') as status:
            for bad in ('', '-a', 'example..org', 'https://example.org', '127.0.0.256', 'host:443'):
                with self.assertRaises(RuntimeError):
                    lan.action(self.root, ['status', '--target=' + bad])
            status.assert_not_called()
            for value, expected in [('172.16.85.55','172.16.85.55'), ('Example.ORG','example.org'),
                                    ('例子.测试','xn--fsqu00a.xn--0zwm56d'), ('fedora','fedora')]:
                lan.action(self.root, ['status', '--target', value])
                status.assert_called_with(self.root, expected)

    def test_multiple_addresses_share_one_report_and_one_controller_snapshot(self):
        self.route = 'destination: 8.0.0.0\nmask: 254.0.0.0\ninterface: utun101'
        addresses = [ipaddress.ip_address(value) for value in ['8.8.8.8', '8.8.4.4']]
        self.config['tun']['inet4-address'] = ['198.18.0.1/30']
        with patch.object(routes.dns, 'resolve', return_value=('real.example', addresses, 14)):
            result = self.report('alias.example')
        for detail in ('real.example', '14 ms', '8.8.8.8', '8.8.4.4', '198.18.0.2  Mihomo TUN utun101'):
            self.assertIn(detail, result)
        self.assertEqual(result.count('●  系统路由'), 1)
        self.assertEqual(self.api.request.call_count, 2)

    def test_dual_stack_reports_both_routes(self):
        def read(*cmd):
            if cmd[0] == '/sbin/route' and cmd[-1] == '::1':
                return 'destination: ::1\ninterface: lo0\nflags: <HOST>'
            return self.read(*cmd)
        addresses = list(map(ipaddress.ip_address, ('172.16.85.55', '::1')))
        with patch.object(routes.dns, 'resolve', return_value=('mixed.example', addresses, 1)):
            result = routes.report(self.root, self.links, 'mixed.example', read)
        self.assertIn('路径 2/2', result)
        self.assertIn('lo0', result)
        self.assertIn('fedora', result)

        self.assertIn('├─●  路径 1/2', result)
        self.assertIn('└─●  路径 2/2', result)
        self.assertEqual(result.count('▼  预计路径'), 2)

    def test_main_route_and_bypasses_are_distinct(self):
        result = self.report()
        stages = ['◉  目标地址', '●  本机网络', '●  系统路由', '├─ Mihomo',
                  '●  Tailscale', '●  子网路由器', '▼  预计路径']
        self.assertEqual(sorted(stages, key=result.index), stages)
        self.route = 'destination: 8.0.0.0\nmask: 254.0.0.0\ninterface: utun101'
        via_mihomo = self.report('8.8.8.8')
        self.assertLess(via_mihomo.index('├─ Tailscale'), via_mihomo.index('●  Mihomo'))

    def test_color_follows_terminal_and_plain_text_preserves_graph(self):
        class TTY(io.StringIO):
            def isatty(self):
                return True
        def draw(stream):
            console = Console(stream)
            console.columns = 80
            return routes.report(self.root, self.links, '172.16.85.55', self.read, console=console)
        with patch.dict(os.environ, {'TERM':'xterm-256color'}):
            os.environ.pop('NO_COLOR', None)
            colored = draw(TTY())
            self.assertIn('\033[1;32m', colored)
            self.assertIn('\033[1;94m', colored)
            plain = draw(io.StringIO())
            self.assertEqual(ANSI.sub('', colored), plain)
            os.environ['NO_COLOR'] = '1'
            self.assertEqual(draw(TTY()), plain)
            os.environ.pop('NO_COLOR')
            os.environ['TERM'] = 'dumb'
            self.assertEqual(draw(TTY()), plain)

    def test_narrow_colored_output_wraps_without_breaking_rails(self):
        self.state['Peer']['small']['HostName'] = '一个很长的主机名' * 8
        console = Console(io.StringIO())
        console.color = True
        for columns in [32, 40, 60, 80]:
            console.columns = columns
            text = routes.report(self.root, self.links, '172.16.85.55', self.read, console=console)
            for line in text.splitlines():
                self.assertLessEqual(width(line), columns, line)
                self.assertNotIn('\033', ANSI.sub('', line))
            self.assertIn('│', text)

    def test_no_route_ends_in_error_not_green_result(self):
        self.route = ''
        console = Console(io.StringIO())
        console.color = True
        text = routes.report(self.root, self.links, '172.16.85.55', self.read, console=console)
        self.assertIn('\033[1;31m', text)
        self.assertIn('×  路径中止', ANSI.sub('', text))
        self.assertNotIn('预计路径', text)

    def test_magicdns_short_name_uses_configured_suffix(self):
        with patch.object(routes.dns, 'resolve', return_value=(
                'fedora.tail.ts.net', [ipaddress.ip_address('100.100.3.3')], 7)):
            result = self.report('fedora')
        self.assertIn('搜索域', result)
        self.assertIn('tail.ts.net → 100.100.100.100', result)
        self.assertIn('Tailscale MagicDNS', result)
        self.assertNotIn('198.18.0.2', result)

    def test_shared_ip_other_domain_is_not_a_match(self):
        self.route = 'destination: 8.0.0.0\nmask: 254.0.0.0\ninterface: utun101'
        self.active = [{'metadata': {'destinationIP': '8.8.8.8', 'host': name}, 'chains': [chain]}
                       for name, chain in [('other.example','do-not-show'), ('site.example','right-node')]]
        with patch.object(routes.dns, 'resolve', return_value=('site.example', [ipaddress.ip_address('8.8.8.8')], 1)):
            result = self.report('site.example')
        self.assertIn('right-node', result)
        self.assertNotIn('do-not-show', result)

    def test_timeout_keeps_dns_diagnostics_with_no_external_fallback(self):
        with patch.object(routes.dns.sp, 'run', side_effect=sp.TimeoutExpired('lookup', 6)) as run:
            with self.assertRaisesRegex(RuntimeError, '系统解析超时') as error:
                self.report('missing.example')
            self.assertIn('198.18.0.2', str(error.exception))
            self.assertEqual(run.call_count, 1)

    def test_private_mode_never_resolves_and_ip_never_uses_dns(self):
        with patch.object(lan, 'snapshot', return_value=self.links), patch.object(lan, 'private', return_value=True), \
             patch.object(lan, 'load', return_value={}), patch.object(routes.dns, 'resolve') as resolve, \
             patch('builtins.print'):
            with self.assertRaisesRegex(RuntimeError, '私密传输'):
                lan.status(self.root, 'site.example')
            self.report('172.16.85.55')
            resolve.assert_not_called()

    def test_macos_native_lookup_preserves_scope_and_deduplicates(self):
        row = (socket.AF_INET6, None, None, 'cam.local', ('fe80::1', 0, 0, 4))
        with patch.object(socket, 'getaddrinfo', return_value=[row, row]), \
             patch.object(socket, 'if_indextoname', return_value='en3'):
            canonical, addresses, _ = routes.dns.system_lookup('cam.local')
        self.assertEqual(canonical, 'cam.local')
        self.assertEqual(addresses, ['fe80::1%en3'])
        self.assertIn('Bonjour', routes.dns.resolver_info(RESOLVERS, 'cam.local', canonical, {})[0][1])


RESOLVERS = """
resolver #1
  search domain[0] : tail.ts.net
  nameserver[0] : 100.100.100.100
  if_index : 16 (utun8)
  order : 100400
resolver #2
  nameserver[0] : 198.18.0.2
  order : 1
resolver #3
  domain : tail.ts.net.
  nameserver[0] : 100.100.100.100
  if_index : 16 (utun8)
resolver #4
  domain : local
  options : mdns
DNS configuration (for scoped queries)
resolver #1
  nameserver[0] : 192.168.128.1
"""
