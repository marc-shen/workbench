import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

REPO=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(REPO/'libexec'),str(REPO/'lib')]
import mihomo_updates as updates
import macos_network as mac
import deck_network as deck
from workbench import builtin


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        folder=self.root/'config/mihomo';folder.mkdir(parents=True)
        for name in ('config.yaml','provider.yaml','subscription.url'):
            (folder/name).write_text('original-'+name)
        self.original={p.name:p.read_bytes() for p in folder.iterdir()}

    def asset(self,name,version):
        folder=self.root/'apps'/name/version;folder.mkdir(parents=True)
        (folder/('index.html' if name=='metacubexd' else 'mihomo')).write_text(version)
        return folder

    def unchanged_subscription(self):
        for name,content in self.original.items():
            self.assertEqual((self.root/'config/mihomo'/name).read_bytes(),content)

    def test_ui_update_switches_only_dashboard_and_does_not_restart(self):
        old=self.asset('metacubexd','old');new=self.asset('metacubexd','new')
        pointer=old.parent/'current';pointer.symlink_to(old)
        with patch.object(updates,'prepare_asset',return_value=(new,'test')),patch.object(updates.sp,'run') as run:
            updates.update_asset(self.root,'ui','macos')
        self.assertEqual(pointer.resolve(),new);self.assertTrue(old.exists())
        run.assert_not_called();self.unchanged_subscription()

    def test_invalid_dashboard_candidate_leaves_current_ui_intact(self):
        old=self.asset('metacubexd','old');pointer=old.parent/'current';pointer.symlink_to(old)
        package=self.root/'ui.tgz'
        with tarfile.open(package,'w:gz') as stream:
            item=tarfile.TarInfo('index.html');item.size=4;stream.addfile(item,io.BytesIO(b'test'))
        with patch.object(updates,'asset_spec',return_value={'version':'new'}), \
                patch.object(updates,'archive',return_value=package):
            with self.assertRaisesRegex(RuntimeError,'DNS settings bundle'):
                updates.update_asset(self.root,'ui','macos')
        self.assertEqual(pointer.resolve(),old);self.unchanged_subscription()

    def test_mac_failed_activation_restores_managed_core_pointer(self):
        old=self.asset('mihomo','old');new=self.asset('mihomo','new')
        pointer=old.parent/'current';pointer.symlink_to(old)
        with patch.object(updates,'prepare_asset',return_value=(new,'test')), \
                patch.object(mac,'SYSTEM',self.root/'system'), \
                patch.object(updates.sp,'run',return_value=Mock(returncode=0)), \
                patch.object(mac,'apply',side_effect=RuntimeError('activation failed')):
            with self.assertRaisesRegex(RuntimeError,'activation failed'):
                updates.update_asset(self.root,'core','macos')
        self.assertEqual(pointer.resolve(),old);self.unchanged_subscription()

    def test_mac_stopped_service_is_not_started_by_core_update(self):
        old=self.asset('mihomo','old');new=self.asset('mihomo','new')
        pointer=old.parent/'current';pointer.symlink_to(old)
        with patch.object(updates,'prepare_asset',return_value=(new,'test')), \
                patch.object(mac,'SYSTEM',self.root/'system'), \
                patch.object(updates.sp,'run',return_value=Mock(returncode=1)),patch.object(mac,'apply') as apply:
            updates.update_asset(self.root,'core','macos')
        apply.assert_not_called();self.assertEqual(pointer.resolve(),new);self.unchanged_subscription()

    def test_deck_failed_restart_restores_core_and_restarts_previous(self):
        old=self.asset('mihomo','old');new=self.asset('mihomo','new')
        pointer=old.parent/'current';pointer.symlink_to(old)
        with patch.object(updates,'prepare_asset',return_value=(new,'test')), \
                patch.object(updates.sp,'run',return_value=Mock(returncode=0)) as run, \
                patch('network_diagnostics.wait_ready',side_effect=OSError('not ready')):
            with self.assertRaisesRegex(RuntimeError,'restored the previous core'):
                updates.update_asset(self.root,'core','steamdeck')
        self.assertEqual(pointer.resolve(),old)
        self.assertEqual(sum(c.args[0]==['systemctl','--user','restart','mihomo'] for c in run.call_args_list),2)
        self.unchanged_subscription()

    def test_public_targets_reach_correct_platform_backend(self):
        for system,script in [('macos','macos_network.py'),('steamdeck','deck_network.py')]:
            for target in ('subscription','core','ui'):
                with self.subTest(system=system,target=target),patch.object(builtin,'detect',return_value=system), \
                        patch.object(builtin,'backend',return_value=0) as backend:
                    self.assertEqual(builtin.main('mihomo',['upgrade',target]),0)
                    if target == 'ui':
                        backend.assert_called_once_with('mihomo_fix.py', '--prefix', builtin.ROOT, '--system', system)
                    else:
                        backend.assert_called_once_with(script,'mihomo','update',target)

    def test_existing_linux_services_can_update_dashboard_without_deck_backend(self):
        for system in ('fedora', 'ubuntu', 'debian'):
            with self.subTest(system=system), patch.object(builtin, 'detect', return_value=system), \
                    patch.object(builtin, 'backend', return_value=0) as backend:
                self.assertEqual(builtin.main('mihomo', ['upgrade', 'ui']), 0)
                backend.assert_called_once_with('mihomo_fix.py', '--prefix', builtin.ROOT, '--system', system)
                backend.reset_mock()
                for target in ('subscription', 'core'):
                    with self.assertRaisesRegex(RuntimeError, '此平台目前支持'):
                        builtin.main('mihomo', ['upgrade', target])
                backend.assert_not_called()

    def test_subscription_dispatch_does_not_update_assets(self):
        with patch('mihomo_deck.daily_update') as daily,patch.object(updates,'update_asset') as asset:
            deck.dispatch(self.root,'mihomo','update','subscription')
        daily.assert_called_once_with(self.root);asset.assert_not_called()

    def test_bare_update_only_shows_help_and_completion_lists_three_targets(self):
        env=dict(os.environ,SOFTWARE_HOME=str(self.root/'uncreated'))
        result=subprocess.run([sys.executable,REPO/'bin/workbench','mihomo','update'],env=env,
                              capture_output=True,text=True,check=True)
        for target in ('subscription','core','ui'):self.assertIn(target,result.stdout)
        self.assertFalse((self.root/'uncreated').exists())
        result=subprocess.run([sys.executable,REPO/'bin/workbench','--complete','targets','mihomo','update'],
                              env=env,capture_output=True,text=True,check=True)
        self.assertEqual(set(result.stdout.splitlines()),{'subscription','core','ui'})
