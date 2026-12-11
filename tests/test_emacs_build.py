"""Reuse existing source builds without invoking configure, make, or Pixi."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(REPO/'libexec'),str(REPO/'lib')]
import emacs_build as reuse
from workbench import provision
spec=importlib.util.spec_from_file_location('build_emacs',REPO/'libexec/build-emacs.py')
build=importlib.util.module_from_spec(spec);spec.loader.exec_module(build)

class EmacsBuildTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.app=self.root/'apps/emacs/31.1-existing'
        for folder in ('bin','launch'):
            (self.app/folder).mkdir(parents=True)
            for command in ('emacs','emacsclient','etags','ebrowse'):
                binary=self.app/folder/command
                binary.write_text('#!/bin/sh\nprintf 31.1\n');binary.chmod(0o755)
        (self.app.parent/'current').symlink_to(self.app)
        self.record=dict(name='emacs',version='31.1',backend='source',platform='linux-64',
                         dependencies='system',source_commit=None,
                         configure=['--prefix='+str(self.app),*reuse.configure_flags('system')])
        self.save()

    def save(self):
        (self.app/'receipt.json').write_text(json.dumps(self.record))

    def reason(self,**kwargs):
        options=dict(version='31.1',dependencies='system',host_platform='linux-64')
        options.update(kwargs)
        return reuse.rebuild_reason(self.root,**options)

    def fetch(self,url,destination):
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_text('emacs-31.1.tar.xz')

    def test_existing_receipts_are_reused_with_real_startup_probe(self):
        for deps in ('system','pixi'):
            with self.subTest(deps=deps):
                self.record.update(dependencies=deps,configure=['--prefix='+str(self.app),*reuse.configure_flags(deps)])
                self.save()
                self.assertIsNone(self.reason(dependencies=deps))

    def test_changed_build_inputs_require_rebuild(self):
        for change in (dict(version='32.1'),dict(dependencies='pixi'),dict(host_platform='linux-aarch64'),dict(source_commit='newcommit')):
            with self.subTest(change=change):self.assertIsNotNone(self.reason(**change))
        self.record['configure'].append('--without-tree-sitter');self.save()
        self.assertIsNotNone(self.reason())
        self.record['configure'].pop();self.record['build_recipe']=0;self.save()
        self.assertIsNotNone(self.reason())

    def test_invalid_or_missing_receipt_requires_rebuild(self):
        for content in ('broken json','[]','null'):
            (self.app/'receipt.json').write_text(content)
            self.assertIsNotNone(self.reason())
        (self.app/'receipt.json').unlink()
        self.assertIsNotNone(self.reason())

    def test_broken_binary_or_version_mismatch_requires_rebuild(self):
        binary=self.app/'launch/emacs'
        for body in ('exit 1','printf 30.2'):
            binary.write_text('#!/bin/sh\n'+body+'\n')
            self.assertIsNotNone(self.reason())
        binary.unlink()
        self.assertIsNotNone(self.reason())

    def test_update_queries_latest_then_skips_all_build_and_dependency_work(self):
        with patch.object(build.s,'fetch',side_effect=self.fetch) as fetch, \
                patch.object(build.s,'host_platform',return_value='linux-64'), \
                patch.object(build.s,'run',side_effect=AssertionError('must not build')), \
                patch.object(build.s,'resolve',side_effect=AssertionError('must not resolve dependencies')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(build.main(['--prefix',str(self.root)]),0)
        fetch.assert_called_once_with('https://ftp.gnu.org/gnu/emacs/',self.root/'downloads/emacs-index.html')
        self.assertIn('[SKIP]',output.getvalue())
        self.assertFalse((self.root/'build').exists())
        self.assertFalse((self.root/'src').exists())
        self.assertEqual((self.app.parent/'current').resolve(),self.app)

    def test_forced_or_new_version_build_failure_keeps_current(self):
        for forced in (False,True):
            with self.subTest(forced=forced):
                def fetch(url,path):
                    self.fetch(url,path)
                    if not forced and path.suffix=='.html':path.write_text('emacs-32.1.tar.xz')
                with patch.object(build.s,'fetch',side_effect=fetch), \
                        patch.object(build.s,'host_platform',return_value='linux-64'), \
                        patch.object(build.s,'run',side_effect=RuntimeError('build attempted')) as run, \
                        contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaisesRegex(RuntimeError,'build attempted'):
                        build.main(['--prefix',str(self.root),*(['--rebuild'] if forced else [])])
                run.assert_called_once()
                self.assertEqual((self.app.parent/'current').resolve(),self.app)

    def test_public_update_forwards_rebuild_and_preserves_existing_modules(self):
        (self.root/'apps/modules/current/init').mkdir(parents=True)
        with patch.object(provision,'backend',return_value=0) as backend:
            self.assertEqual(provision.emacs_action('update',['runtime','--rebuild'],REPO,self.root,'steamdeck'),0)
        backend.assert_called_once_with('build-emacs.py','--deps','pixi','--rebuild')
        with patch.object(provision,'backend',return_value=0) as backend:
            provision.emacs_action('update',[],REPO,self.root,'steamdeck')
        backend.assert_called_once_with('build-emacs.py','--deps','pixi')

    def test_missing_modules_are_still_installed(self):
        with patch.object(provision,'backend',return_value=0) as backend:
            provision.emacs_action('update',['runtime'],REPO,self.root,'steamdeck')
        self.assertEqual([c.args for c in backend.call_args_list],
                         [('build-emacs.py','--deps','pixi'),('build-modules.py',)])

    def test_invalid_rebuild_target_or_platform_is_rejected(self):
        for action,args,platform in (('install',['--rebuild'],'fedora'),
                                     ('update',['packages','--rebuild'],'steamdeck'),
                                     ('update',['--rebuild'],'macos')):
            with self.subTest(args=args,platform=platform),patch.object(provision,'backend') as backend:
                with self.assertRaises(RuntimeError):provision.emacs_action(action,args,REPO,self.root,platform)
                backend.assert_not_called()

if __name__=='__main__':unittest.main()
