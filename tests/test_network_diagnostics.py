"""Optional subnet routes must not block otherwise healthy Deck updates."""
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import network_diagnostics as diagnostics

WARNING = 'Some peers are advertising routes but --accept-routes is false'

class SteamTests(unittest.TestCase):
    def test_tls_retries_preserve_container_ca_and_stop_on_certificate_failure(self):
        with patch.object(diagnostics.time, 'sleep'), patch.object(diagnostics.sp, 'run',
                side_effect=[Mock(returncode=c) for c in (28, 35, 0, 60)]) as run:
            self.assertEqual(diagnostics.steam_https('steam-ca', 'example.org'), 0)
            self.assertEqual(diagnostics.steam_https('steam-ca', 'example.org'), 60)
            for call in run.call_args_list:
                command = call.args[0]
                self.assertEqual(command[command.index('--cacert')+1], 'steam-ca')


class TailscaleHealthTests(unittest.TestCase):
    def check(self, state='Running', health=None, dns=None):
        output=io.StringIO()
        with patch.object(diagnostics, 'dns_issues', return_value=dns or []), \
                patch.object(diagnostics.sp, 'run', return_value=Mock(returncode=0,
                    stdout=json.dumps(dict(BackendState=state, Health=health)))) as run, \
                redirect_stdout(output):
            issues=diagnostics.tailscale_issues()
        # This check only reads status; never enable routes to remove a warning.
        run.assert_called_once_with(['/opt/tailscale/tailscale','status','--json'],
                                    capture_output=True,text=True,timeout=8)
        return issues,output.getvalue()

    def test_declined_routes_are_visible_without_blocking(self):
        issues,output=self.check(health=[WARNING])
        self.assertEqual(issues,[])
        self.assertIn('WARNING: Tailscale: '+WARNING,output)

    def test_warning_does_not_hide_other_health_login_or_dns_issues(self):
        for state,health,dns,expected in (
                ('Running',[WARNING,'Unable to connect to the control server'],[],
                 'Tailscale: Unable to connect to the control server'),
                ('NeedsLogin',[WARNING],[],'Tailscale is not logged in/running'),
                ('Running',[WARNING],['DNS broken'],'DNS broken')):
            with self.subTest(state=state,health=health,dns=dns):
                issues,output=self.check(state,health,dns)
                self.assertEqual(issues,[expected])
                self.assertIn(WARNING,output)

    def test_no_health_notices_is_healthy(self):
        self.assertEqual(self.check(),([],''))

    def test_unreadable_status_still_reports_pending(self):
        for error in (OSError(),subprocess.TimeoutExpired('tailscale',8)):
            with patch.object(diagnostics,'dns_issues',return_value=[]), \
                    patch.object(diagnostics.sp,'run',side_effect=error):
                self.assertEqual(diagnostics.tailscale_issues(),['Cannot read Tailscale health'])

if __name__=='__main__':unittest.main()
