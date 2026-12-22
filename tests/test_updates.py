"""Two-phase updates: inspection never installs; execution trusts only current registry commands."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

REPO=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(REPO/'lib'),str(REPO/'libexec')]
from workbench import cli,engine,updates
from workbench.registry import discover
from update_checks import Checker,Unknown,comparison

class UpdateWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'Software'
        self.components=discover(REPO,self.root)
        self.items=updates.candidates(self.components,'steamdeck',REPO,'steamdeck')

    def report(self,statuses=None):
        def check(item):return dict(status=(statuses or {}).get(item['id'],'current'),current='1.0',latest='2.0',reason='')
        return updates.scan(self.components,REPO,self.root,'steamdeck','steamdeck',checker=Mock(check=check),progress=False)

    def test_inspection_only_records_results_without_running_installers(self):
        with patch.object(engine,'execute',side_effect=AssertionError('no installer')):
            report=self.report({'codex':'update','emacs:packages':'unknown'})
        self.assertTrue(updates.report_path(self.root,'steamdeck','steamdeck').is_file())
        self.assertFalse((self.root/'apps').exists())
        self.assertEqual(next(x for x in report['items'] if x['id']=='codex')['status'],'update')
        self.assertEqual(updates.report_path(self.root,'steamdeck','steamdeck').stat().st_mode & 0o777,0o600)

    def test_groups_expand_once_and_network_targets_are_explicit(self):
        ids=[item['id'] for item in self.items]
        self.assertEqual(len(ids),len(set(ids)))
        for key in ('claude-code','codex','opencode','emacs:runtime','emacs:packages','mihomo:subscription','tailscale','providers:uv','providers:pixi'):
            self.assertIn(key,ids)
        self.assertNotIn('ai-agent',ids)
        self.assertNotIn('profile',ids)

    def test_only_confirmed_changes_and_required_checks_are_planned(self):
        report=self.report({'starship':'update','wezterm':'missing','emacs:packages':'unknown'})
        steps=updates.selected_steps(report,self.items,self.components,REPO,self.root,'steamdeck')
        changed=[(s['component'],s['action']) for s in steps if s['action']=='upgrade']
        self.assertEqual(changed,[('starship','upgrade'),('wezterm','upgrade')])
        self.assertIn(('starship','check'),[(s['component'],s['action']) for s in steps])
        self.assertFalse(any(s['action'] in ('apply','start') or s['component']=='emacs' for s in steps))

    def test_saved_commands_are_ignored_and_separate_components_never_execute(self):
        report=self.report({'tailscale':'update','codex':'missing','claude-code':'update','emacs:runtime':'update','opencode':'update','starship':'update'})
        for row in report['items']:row['command']=['unexpected-command']
        with patch.dict(os.environ,SSH_CONNECTION='remote'):
            steps=updates.selected_steps(report,self.items,self.components,REPO,self.root,'steamdeck')
        change=next(s for s in steps if s['action']=='upgrade')
        self.assertEqual(change['component'],'starship')
        self.assertFalse(any(s['component'] in {'codex','claude-code','opencode','tailscale','emacs'} for s in steps))
        self.assertNotIn('unexpected-command',change['command'])

    def test_stale_expired_or_changed_catalog_report_never_executes(self):
        for scenario in ('snapshot','time','catalog','consumed'):
            with self.subTest(scenario=scenario):
                report=self.report({'codex':'update'})
                if scenario=='snapshot':report['snapshot']='old'
                if scenario=='time':report['checked_at']=time.time()-86401
                if scenario=='catalog':report['catalog']='old'
                if scenario=='consumed':report['consumed_at']=time.time()
                updates.save(updates.report_path(self.root,'steamdeck','steamdeck'),report)
                with patch.object(engine,'execute') as execute,self.assertRaises(RuntimeError):
                    updates.run('upgrade',[],self.components,REPO,self.root,'steamdeck')
                execute.assert_not_called()

    def test_installation_change_after_check_requires_recheck(self):
        self.report()
        app=self.root/'apps/example/current';app.mkdir(parents=True)
        (app/'receipt.json').write_text('{}')
        with self.assertRaisesRegex(RuntimeError,'安装状态已变化'):
            updates.load_report(self.components,REPO,self.root,'steamdeck','steamdeck')

    def test_changed_state_during_scan_is_not_saved(self):
        with patch.object(updates,'snapshot',side_effect=['before','after']),self.assertRaises(RuntimeError):self.report()
        self.assertFalse(updates.report_path(self.root,'steamdeck','steamdeck').exists())

    def test_probe_failure_is_unknown_and_private_details_are_not_reported(self):
        report=updates.scan(self.components,REPO,self.root,'steamdeck','steamdeck',
                            checker=Mock(check=Mock(side_effect=RuntimeError('private-token'))),progress=False)
        self.assertTrue(all(row['status']=='unknown' for row in report['items']))
        self.assertNotIn('private-token',json.dumps(report))
        self.assertEqual(updates.selected_steps(report,self.items,self.components,REPO,self.root,'steamdeck'),[])

    def test_failed_upgrade_points_to_new_inspection_after_partial_changes(self):
        self.report({'providers:pixi':'update','providers:uv':'update'})
        output=io.StringIO()
        with patch.object(engine,'execute',return_value=1),contextlib.redirect_stdout(output):
            self.assertEqual(updates.run('upgrade',[],self.components,REPO,self.root,'steamdeck'),1)
        self.assertIn('wb system update',output.getvalue())
        self.assertIn('wb system upgrade',output.getvalue())

    def test_successful_execution_consumes_report_but_keeps_unknown_visible(self):
        self.report({'starship':'update','node':'unknown'})
        def execute(steps,*args,precondition):
            precondition()
            self.assertEqual([s['component'] for s in steps if s['action']=='upgrade'],['starship'])
            return 0
        with patch.object(engine,'execute',side_effect=execute),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(updates.run('upgrade',[],self.components,REPO,self.root,'steamdeck'),2)
        with self.assertRaisesRegex(RuntimeError,'已使用'):
            updates.load_report(self.components,REPO,self.root,'steamdeck','steamdeck')

    def test_real_executor_only_runs_selected_fixture_component(self):
        for name in ('starship','wezterm'):
            marker=self.root/(name+'-calls')
            self.components[name]['requires']=[]
            self.components[name]['install']={}
            self.components[name]['entrypoint']=[sys.executable,'-c',
                'import sys; from pathlib import Path; '
                'p=Path('+repr(str(marker))+'); p.parent.mkdir(parents=True,exist_ok=True); '
                'p.open("a").write(sys.argv[1]+"\\n")']
        self.report({'starship':'update'})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(updates.run('upgrade',[],self.components,REPO,self.root,'steamdeck'),0)
        self.assertEqual((self.root/'starship-calls').read_text(),'upgrade\ncheck\n')
        self.assertFalse((self.root/'wezterm-calls').exists())

    def test_precondition_runs_under_lock_before_any_command(self):
        self.root.mkdir()
        step=dict(component='fake',action='update',command=[sys.executable,'-c','raise SystemExit(99)'])
        with patch.object(engine,'stream_command') as run,patch.object(engine,'sudo_session') as admin, \
                self.assertRaisesRegex(RuntimeError,'stale'):
            engine.execute([step],REPO,self.root,'steamdeck',precondition=lambda:(_ for _ in ()).throw(RuntimeError('stale')))
        run.assert_not_called();admin.assert_not_called()

    def test_public_update_plan_is_read_only_and_full_upgrade_retains_old_workflow(self):
        for action in (['update'],['upgrade','--all']):
            result=subprocess.run([sys.executable,REPO/'bin/workbench','--prefix',self.root,'--platform','steamdeck',
                                   'system',*action,'--plan','--json'],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            data=json.loads(result.stdout)
            if action==['update']:
                self.assertEqual(data['steps'],[])
                self.assertTrue(data['checks'])
            else:
                self.assertTrue(any(s['action']=='apply' for s in data['steps']))
                self.assertFalse(any(s['component'] in {'codex','claude-code','opencode','tailscale','emacs'} for s in data['steps']))
                self.assertFalse(any(s['component']=='ollama' for s in data['steps']))
            self.assertFalse(self.root.exists())

    def test_ollama_only_in_explicit_all_and_full_profile_install(self):
        for host in ('macos', 'steamdeck', 'ubuntu', 'debian', 'fedora'):
            profile = host if host in ('macos', 'steamdeck') else 'workstation'
            items = updates.candidates(self.components, profile, REPO, host)
            self.assertNotIn('ollama', {item['component'] for item in items})
            install = cli.workflow(self.components, 'install', [], REPO, self.root, host)
            self.assertIn(('ollama', 'install'), [(s['component'], s['action']) for s in install])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(['--prefix', str(self.root), '--platform', host,
                                           'system', 'upgrade', 'all', '--plan', '--json']), 0)
            steps = json.loads(out.getvalue())['steps']
            upgrades = [s for s in steps if s['action'] == 'upgrade']
            names = [s['component'] for s in upgrades]
            for name in ('ollama', 'claude-code', 'opencode', 'codex', 'crossdesk', 'wezterm'):
                self.assertEqual(names.count(name), 1)
            self.assertEqual([s['command'][-1] for s in upgrades if s['component']=='emacs'], ['runtime', 'packages'])
            self.assertFalse(any(s['action'] in ('apply', 'start', 'offer') or '--rebuild' in s['command'] for s in steps))
            network = host in ('macos', 'steamdeck')
            self.assertEqual('tailscale' in names, network)
            if host == 'macos':
                self.assertEqual(names.count('tailscale'), 1)
                self.assertLess(names.index('tailscale'), names.index('mihomo'))
            self.assertEqual([s['command'][-1] for s in upgrades if s['component']=='mihomo'],
                             ['core', 'ui', 'subscription'] if network else [])
            self.assertEqual('gamepad' in names, host == 'macos')
        self.assertFalse(self.root.exists())

    def test_full_upgrade_is_explicit_and_uses_one_executor(self):
        with patch.object(cli, 'detect', return_value='macos'), patch.object(engine, 'execute', return_value=0) as execute:
            with contextlib.redirect_stderr(io.StringIO()):
                for args in (['update', 'all'], ['upgrade', 'all', '--all'], ['upgrade', 'all', 'base']):
                    self.assertEqual(cli.main(['--prefix', str(self.root), 'system', *args]), 1)
            execute.assert_not_called()
            self.assertEqual(cli.main(['--prefix', str(self.root), 'system', 'upgrade', 'all']), 0)
            execute.assert_called_once()
            self.assertIn('ollama', [s['component'] for s in execute.call_args.args[0]])
        with patch.dict(os.environ, SSH_CONNECTION='remote'):
            steps = cli.workflow(self.components,'upgrade',['all'],REPO,self.root,'steamdeck')
        self.assertEqual([s['manual_command'] for s in steps if s.get('deferred_reason')],
                         [['wb', 'mihomo', 'upgrade', 'core'], ['wb', 'tailscale', 'upgrade']])

    def test_read_only_component_and_group_never_call_installers_or_overwrite_report(self):
        with patch.object(cli, 'detect', return_value='macos'), patch.object(engine, 'execute') as execute, \
                patch.object(Checker, 'check', return_value=comparison('1.0','2.0')), \
                contextlib.redirect_stderr(io.StringIO()) as stderr:
            for name in ('codex', 'claude-code', 'opencode', 'ai-agent', 'tailscale', 'emacs', 'profile', 'node', 'ollama'):
                with self.subTest(name=name), contextlib.redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(cli.main(['--prefix',str(self.root),name,'update','--json']), 0)
                    result = json.loads(stdout.getvalue())
                    self.assertEqual(len(result['items']), 3 if name == 'ai-agent' else 1)
            self.assertEqual(stderr.getvalue(), '')
            self.assertEqual(cli.main(['--prefix',str(self.root),'emacs','update','runtime','--rebuild']), 1)
        execute.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_full_upgrade_excludes_indirect_emacs_and_group_actions_on_all_platforms(self):
        from workbench.brew import entries
        self.assertFalse(any(name == 'emacs-app' for _, name, _ in entries(REPO/'platforms/macos/Brewfile')))
        for host in ('macos','steamdeck','ubuntu','debian','fedora'):
            steps = cli.workflow(self.components,'upgrade',[],REPO,self.root,host)
            self.assertFalse(any(s['component'] == 'ollama' for s in steps))
            self.assertFalse(any(s['component'] in {'codex','claude-code','opencode','tailscale','emacs'} for s in steps))
            for step in steps:
                if step['component'] == 'profile':
                    self.assertIn('shell',step['command'])

    def test_separate_items_do_not_trigger_or_block_system_upgrade(self):
        report = self.report({'codex':'update','opencode':'update','claude-code':'missing','emacs:runtime':'unknown','tailscale':'missing'})
        with patch.object(engine,'execute') as execute, contextlib.redirect_stdout(io.StringIO()) as output:
            updates.show(report)
            self.assertEqual(updates.run('upgrade',[],self.components,REPO,self.root,'steamdeck'),0)
        execute.assert_not_called()
        self.assertIn('==> 单独升级',output.getvalue())
        for name in ('codex', 'claude-code', 'opencode', 'tailscale'):
            self.assertIn(name,output.getvalue())
        self.assertIn('需要确认',output.getvalue())
        self.assertNotIn('wb system upgrade',output.getvalue())
        with patch.dict(os.environ, WB_VERBOSE='1'), contextlib.redirect_stdout(io.StringIO()) as verbose:
            updates.show(report)
        for name in ('codex', 'claude-code', 'opencode', 'ai-agent'):
            self.assertIn(f'wb {name} upgrade',verbose.getvalue())

    def test_default_system_output_only_lists_changes_and_unresolved_items(self):
        report = self.report({'ruff':'update','codex':'update','emacs:packages':'update','node':'unknown'})
        packages = next(row for row in report['items'] if row['id'] == 'emacs:packages')
        packages.update(current='本地 ELPA 索引',latest='本地 ELPA 索引',
                        reason='本地 ELPA 索引有 14 个扩展可升级，不含 Git 扩展')
        with patch.dict(os.environ, WB_VERBOSE='0'), contextlib.redirect_stdout(io.StringIO()) as out:
            updates.show(report)
        for needle in ('可升级 (1)', 'wb system upgrade', 'ruff', '需要确认 (1)', 'node', '单独升级 (2)',
                       'codex', '14 个扩展', 'ELPA'):
            self.assertIn(needle, out.getvalue())
        for noise in ('claude-code', 'emacs:runtime','tailscale','wb codex upgrade','检查完成','仅检查'):
            self.assertNotIn(noise, out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            updates.show(report, as_json=True)
        self.assertEqual(json.loads(out.getvalue()), report)
        with patch.dict(os.environ, WB_VERBOSE='0'), contextlib.redirect_stdout(io.StringIO()) as out:
            updates.show(self.report())
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertIn('无需升级',out.getvalue())

    def test_new_agent_member_automatically_stays_out_of_both_system_upgrade_paths(self):
        self.components['ai-agent']['members'].append('starship')
        items = updates.candidates(self.components,'steamdeck',REPO,'steamdeck')
        self.assertTrue(next(i['separate'] for i in items if i['component'] == 'starship'))
        report = self.report({'starship':'update'})
        self.assertEqual(updates.selected_steps(report,items,self.components,REPO,self.root,'steamdeck'), [])
        full = cli.workflow(self.components,'upgrade',[],REPO,self.root,'steamdeck')
        self.assertFalse(any(s['component'] == 'starship' for s in full))

    def test_provider_upgrade_already_satisfies_install_dependency(self):
        report = self.report({'providers:uv':'update', 'ruff':'update'})
        steps = updates.selected_steps(report,self.items,self.components,REPO,self.root,'steamdeck')
        self.assertEqual([s['action'] for s in steps if s['component'] == 'providers'], ['upgrade','check'])

    def test_software_app_update_rejects_reinstall_without_writes(self):
        result = subprocess.run([sys.executable, REPO/'libexec/software-app','update','fd','--reinstall',
                                 '--prefix',self.root],capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertIn('--reinstall requires upgrade', result.stderr)
        self.assertFalse(self.root.exists())

    def test_public_upgrade_without_check_does_not_execute(self):
        with patch.object(cli,'detect',return_value='steamdeck'),patch.object(engine,'execute') as execute, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(['--prefix',str(self.root),'system','upgrade']),1)
        execute.assert_not_called()

class CheckerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.components=discover(REPO,self.root)
        self.checker=Checker(REPO,self.root,'steamdeck',self.components)

    def test_version_comparison_does_not_downgrade(self):
        self.assertEqual(comparison('1.10.0','v1.9.0')['status'],'ahead')
        self.assertEqual(comparison('1.0','1.0.0')['status'],'current')
        self.assertEqual(comparison(None,'rust-v0.177.1')['status'],'missing')
        self.assertEqual(comparison('20240203-110809-5046fc22','20240203-110809-5046fc22')['status'],'current')

    def test_release_api_error_uses_official_latest_page(self):
        with patch.object(self.checker,'get',side_effect=[Unknown('HTTP error'),'<include-fragment src="/openai/codex/releases/expanded_assets/rust-v0.177.1">']):
            self.assertEqual(self.checker.release('openai/codex'),'0.177.1')

    def test_pixi_dry_run_uses_copy_and_detects_dependency_build_changes(self):
        app=self.root/'apps/fd/current';app.mkdir(parents=True)
        for name in ('pixi.toml','pixi.lock'):(app/name).write_text('original')
        record=dict(version='1.0')
        changes={'version':1,'environment':{'default':{'linux-64':[dict(name='libgcc',after={'conda':'libgcc-16.0-build.conda'})]}}}
        def command(argv,**kwargs):
            self.assertIn('--dry-run',argv);self.assertIn('--no-install',argv)
            manifest=Path(argv[-1]);self.assertNotEqual(manifest.parent,app)
            self.assertEqual(manifest.read_text(),'original')
            return json.dumps(changes)
        with patch.object(self.checker,'receipt',return_value=record),patch.object(self.checker,'command',side_effect=command):
            result=self.checker.pixi('fd',self.components['fd']['install'])
        self.assertEqual(result['status'],'update')
        self.assertEqual(result['latest'],'1.0')
        self.assertEqual((app/'pixi.lock').read_text(),'original')

    def test_uv_lists_metadata_only_and_not_installs(self):
        python=self.root/'data/uv/tools/ruff/bin/python';python.parent.mkdir(parents=True);python.touch()
        with patch.object(self.checker,'command',side_effect=[json.dumps([dict(name='ruff',version='1.0')]),json.dumps([dict(name='ruff',version='1.0',latest_version='1.1')])]) as command:
            result=self.checker.uv(self.components['ruff']['install'])
        self.assertEqual(result['status'],'update')
        self.assertTrue(all('list' in c.args[0] and 'install' not in c.args[0] for c in command.call_args_list))

    def test_plugin_uses_ls_remote_not_fetch_and_preserves_dirty_checkouts(self):
        folder=self.root/'share/zsh/plugins/fzf-tab';folder.mkdir(parents=True)
        with patch.object(self.checker,'command',side_effect=['','a'*40,'https://example.invalid/repo','b'*40+'\tHEAD']) as command:
            result=self.checker.plugin('fzf-tab')
        self.assertEqual(result['status'],'update')
        self.assertIn('ls-remote',command.call_args_list[-1].args[0])
        with patch.object(self.checker,'command',return_value='M changed'),self.assertRaises(Unknown):self.checker.plugin('fzf-tab')

if __name__=='__main__':unittest.main()
