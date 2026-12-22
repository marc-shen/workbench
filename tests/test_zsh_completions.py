"""Exercise real Zsh completion widgets without executing completed commands."""
import importlib.util
import fcntl
import os
import sys
from toml_helpers import dumps
from pathlib import Path
import pty
import select
import shutil
import subprocess
import struct
import termios
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
ZSH = shutil.which('zsh')
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
SPEC = importlib.util.spec_from_file_location('network', REPO / 'libexec/deck_network.py')
network = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(network)


@unittest.skipUnless(ZSH, 'Zsh is required')
class CompletionTests(unittest.TestCase):
    def complete(self, command):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            root = home / 'Software'
            binary = root / 'apps/demo/v1/bin/demo-tool'
            binary.parent.mkdir(parents=True)
            binary.write_text('#!/bin/sh\nexit 0\n')
            binary.chmod(0o755)
            plugin = root / 'extensions/extra'
            plugin.mkdir(parents=True)
            import json
            (plugin / 'component.toml').write_text(dumps(dict(schema=1,category='cli',name='extra',description='Test extension',platforms=['macos','steamdeck','fedora','ubuntu'],entrypoint=['/bin/false'],actions={name:{'description':name} for name in ['list','install','update','check']})))
            output = home / 'matches'
            (home / '.zshrc').write_text('''
fpath=("$WORKBENCH_HOME/config/shell/completions" $fpath)
autoload -Uz compinit
compinit -D
zstyle ':completion:*:descriptions' format '[%d]'
zstyle ':completion:*:*:workbench:*' group-name ''
PROMPT='READY> '
LISTMAX=0
_capture_complete() {
  compadd() {
    if (( ! ${argv[(Ie)-O]} && ! ${argv[(Ie)-A]} )); then
      local -a captured displayed
      builtin compadd -A captured "$@"
      (( ! $#captured )) || print -rl -- "${captured[@]}" >> "$COMPLETION_CAPTURE"
      local display_index=${argv[(Ie)-d]}
      if (( $#captured && display_index )); then
        local display_name=${argv[display_index+1]}
        displayed=("${(@P)display_name}")
      fi
      local item
      for item in "${displayed[@]}"; do
        print -r -- "__DISPLAY__$item" >> "$COMPLETION_CAPTURE"
      done
      local group_index=${argv[(Ie)-J]}
      if (( $#captured && group_index )); then
        print -r -- "__GROUP__${argv[group_index+1]}" >> "$COMPLETION_CAPTURE"
      fi
    fi
    builtin compadd "$@"
  }
  _main_complete
  unfunction compadd
  print -r -- __DONE__ >> "$COMPLETION_CAPTURE"
}
zle -C capture-complete complete-word _capture_complete
bindkey '^I' capture-complete
''')
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            env = dict(os.environ, HOME=tmp, ZDOTDIR=tmp, WORKBENCH_HOME=str(REPO),
                       SOFTWARE_HOME=str(root), PATH=str(Path(sys.executable).parent)+os.pathsep+os.environ.get('PATH',''), COMPLETION_CAPTURE=str(output), TERM='xterm-256color')
            proc = subprocess.Popen([ZSH, '-d', '-i'], env=env, cwd=REPO,
                                    stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            os.close(slave)
            transcript = b''
            try:
                deadline = time.monotonic() + 8
                while b'READY> ' not in transcript and time.monotonic() < deadline:
                    if select.select([master], [], [], .05)[0]:
                        transcript += os.read(master, 65536)
                self.assertIn(b'READY> ', transcript, transcript.decode(errors='replace'))
                os.write(master, command.encode() + b'\t')
                while time.monotonic() < deadline:
                    if select.select([master], [], [], .05)[0]:
                        transcript += os.read(master, 65536)
                    if output.exists() and '__DONE__' in output.read_text():
                        lines=output.read_text().splitlines()
                        self.completion_groups=[line.removeprefix('__GROUP__') for line in lines if line.startswith('__GROUP__')]
                        self.completion_display=[line.removeprefix('__DISPLAY__') for line in lines if line.startswith('__DISPLAY__')]
                        self.completion_transcript=transcript.decode(errors='replace')
                        return {line for line in lines if not line.startswith('__')}
                self.fail('Completion timed out: ' + transcript.decode(errors='replace'))
            finally:
                # Release the PTY before waiting. A long completion menu can
                # otherwise leave Zsh blocked writing to an undrained terminal.
                os.close(master)
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

    def test_category_and_tag_filters(self):
        self.assertTrue({'development', 'terminal', 'network'} <= self.complete('workbench list --category '))
        self.assertIn('runtime', self.complete('workbench list --tag '))
        self.assertIn('development', self.complete('workbench --category '))

    def test_workbench_plugins_actions_and_names(self):
        self.assertTrue({'list', 'check', 'install', 'update'} <= self.complete('workbench fzf-tab '))
        self.assertTrue({'fzf-tab', 'zsh-autosuggestions'} <= self.complete('workbench '))

    def test_self_update_is_top_level_and_only_completes_flags(self):
        self.assertIn('self-update', self.complete('wb '))
        matches = self.complete('wb self-update --')
        self.assertTrue({'--help', '--plan', '--json'} <= matches)
        self.assertNotIn('update', matches)

    def test_ai_agent_group_completes_actions(self):
        self.assertIn('ai-agent', self.complete('wb '))
        self.assertTrue({'install', 'update', 'check', 'list'} <= self.complete('wb ai-agent '))
        self.assertIn('--plan', self.complete('wb ai-agent install --'))

    def test_workbench_components_have_distinct_category_groups(self):
        names=self.complete('workbench --platform macos ')
        self.assertIn('font',names)
        self.assertIn('extra',names)
        self.assertNotIn('gcc',names)
        groups=list(dict.fromkeys(self.completion_groups))
        for group in ('management','cli','terminal','development','editors','network','latex','fonts','input'):
            self.assertIn('workbench-'+group,groups)
        self.assertLess(groups.index('workbench-management'),groups.index('workbench-fonts'))

    def test_font_actions_and_action_specific_options(self):
        self.assertTrue({'list','check','outdated','install','update'} <= self.complete('workbench --platform macos font '))
        options=self.complete('workbench --platform macos font check --')
        self.assertIn('--plan',options)
        self.assertFalse({'--probe','--only','--shared','--reinstall'} & options)
        self.assertIn('--shared',self.complete('workbench components create --'))
        self.assertTrue({'--only','--config-only'} <= self.complete('workbench profile apply --'))

    def test_wb_rows_align_and_fit_default_wezterm_window(self):
        from workbench.ui import width
        names = self.complete('wb --platform macos ')
        rows = self.completion_display
        self.assertGreater(len(rows), 30)
        self.assertEqual(len({row.index(' -- ') for row in rows}), 1)
        # Leave room for fzf's cursor, marker and group prefix.
        self.assertTrue(all(width(row) <= 74 for row in rows))
        self.assertTrue(all(name == name.strip() for name in names))
        self.assertIn('zsh-syntax-highlighting', names)

    def test_commands_without_targets_do_not_offer_repository_files(self):
        matches=self.complete('workbench --platform macos font check ')
        self.assertFalse({'README.md','components','lib','tests','bootstrap.sh'} & matches)

    def test_lists_at_profile_and_network_entry(self):
        self.assertIn('list', self.complete('workbench profile '))

    def test_manage_profile_scope(self):
        self.assertTrue({'all', 'shell', 'emacs', 'helix', 'network'} <= self.complete('workbench profile apply --only '))

    def test_bootstrap_only_has_bootstrap_options(self):
        matches = self.complete('./bootstrap.sh --')
        self.assertTrue({'--plan', '--offline', '--prefix'} <= matches)
        self.assertNotIn('--only', matches)

    def test_components_actions_and_canonical_names(self):
        names = self.complete('workbench ')
        self.assertIn('components', names)
        self.assertNotIn('modules', names)
        self.assertTrue({'list', 'check', 'create'} <= self.complete('workbench components '))
        self.assertIn('upgrade', self.complete('workbench profile '))

    def test_manage_discovers_new_modules(self):
        self.assertTrue({'profile', 'node', 'mihomo', 'extra'} <= self.complete('workbench '))

    def test_manage_discovers_extension_actions(self):
        self.assertTrue({'install', 'update', 'check'} <= self.complete('workbench extra '))

    def test_manage_network_delegates_service_and_action_completion(self):
        self.assertTrue({'update', 'check', 'status'} <= self.complete('workbench mihomo '))

    @unittest.skipUnless(shutil.which('tailscale'), 'Requires the Tailscale CLI')
    def test_native_tailscale_commands_flags_and_values(self):
        self.assertTrue({'set', 'status', 'ping'} <= self.complete('tailscale '))
        self.assertTrue({'--accept-dns', '--accept-routes'} <= self.complete('tailscale set '))
        self.assertEqual({'true', 'false'}, self.complete('tailscale set --accept-dns='))

    def test_software_manifest_names(self):
        self.assertTrue({'node', 'zsh', 'ripgrep'} <= self.complete('software-app install '))

    def test_software_versions(self):
        self.assertIn('v1', self.complete('software-app run demo '))

    def test_software_commands(self):
        self.assertIn('demo-tool', self.complete('software-app run demo v1 '))

    def test_build_wrapper_forwards_completion(self):
        self.assertIn('status', self.complete('deck-build git '))


if __name__ == '__main__':
    unittest.main()
