"""Terminal filtering must not alter logging, exit codes or interactive prompts."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO/'lib'))
from workbench.engine import execute
from workbench.process import stream_command
from workbench.ui import ANSI, Console
from workbench.upgrade_output import UpgradeOutput


class TTY(io.StringIO):
    def isatty(self):
        return True


class UpgradeOutputTests(unittest.TestCase):
    def test_noisy_upgrade_is_quiet_but_log_has_full_commands_progress_and_failure(self):
        lines = [
            '[DOWNLOAD] 使用已配置的代理；支持重试、续传和进度显示。',
            '+ /usr/bin/python3 -B /path/installer_curl.py --curl /usr/bin/curl --cache /var/cache',
            '[DOWNLOAD] release.json: attempt 1/4, resume 0.0 MiB',
            '[DOWNLOAD] complete 12/12 bytes, 1024 B/s, 0.1s',
            '[DOWNLOAD] uv.tar.gz: attempt 1/16, resume 0.0 MiB',
            '[DOWNLOAD] progress 2048/4096 bytes, 1024 B/s, 2.0s',
            '[DOWNLOAD] curl exit 18; retrying',
            '[DOWNLOAD] uv.tar.gz: attempt 2/16, resume 0.1 MiB',
            '[DOWNLOAD] complete 4096/4096 bytes, 1024 B/s, 2.0s',
            '[ERROR] SHA256 mismatch',
        ]
        script = 'import sys; print(' + repr('\n'.join(lines)) + '); sys.exit(7)'
        step = dict(component='providers', action='upgrade', command=[sys.executable, '-c', script, 'uv'])
        with tempfile.TemporaryDirectory() as tmp, patch('os.geteuid', return_value=1000), \
                patch.dict(os.environ, WB_VERBOSE='0'), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(execute([step], REPO, Path(tmp), 'macos'), 7)
            log = next((Path(tmp)/'logs').glob('*.log')).read_text()
        for line in lines:
            self.assertIn(line, log)
        self.assertIn('code=7', log)
        for noise in ('installer_curl.py', '已配置的代理', 'attempt', 'release.json', ' B/s', '\x1b', '\r'):
            self.assertNotIn(noise, out.getvalue())
        for visible in ('SHA256 mismatch', '[FAIL]', '日志'):
            self.assertIn(visible, out.getvalue())

    def test_completed_upgrade_only_leaves_one_line_per_target_and_keeps_raw_log(self):
        noise = [
            'json: available (pixi: vscode-langservers-extracted)', '✔ Updated lock file',
            'Environment: default', '  + (conda) libcxx 23.1.7 hc645fd0_0',
            '[WAIT] json-language-server upgrade：已运行 17秒，等待安装器输出…',
            '[RETRY] 网络传输中断，重试 pixi install（2/3）',
            'Resolved 1 package in 1.39s', 'Installed 1 executable: ruff',
            '[CROSSDESK 3/4] 安装 v1.7.13', 'Certificate Chain:', '   SHA256 Fingerprint:',
            '    99 EB 53 E9 C2 95 63 57', 'installer:PHASE:正在验证软件包…',
            'installer:%97.750000', 'installer: The upgrade was successful.',
            'json: LSP initialize/shutdown OK', '[OK] CrossDesk v1.7.13',
        ]
        def step(name, action, lines):
            return dict(component=name, action=action, command=[
                sys.executable, '-c', 'print(' + repr('\n'.join(lines)) + ')'])
        steps = [step('providers', 'install', ['dependency ready']),
                 step('json-language-server','upgrade',noise[:6]), step('crossdesk','upgrade',noise[6:]),
                 step('json-language-server','check',noise[-2:]),step('crossdesk','check',noise[-1:])]
        with tempfile.TemporaryDirectory() as tmp, patch('os.geteuid',return_value=1000), \
                patch.dict(os.environ, WB_VERBOSE='0'), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(execute(steps,REPO,Path(tmp),'steamdeck'),0)
            log = next((Path(tmp)/'logs').glob('*.log')).read_text()
        for line in noise:
            self.assertIn(line, log)
            self.assertNotIn(line,out.getvalue())
        self.assertEqual(len(out.getvalue().splitlines()),4)
        self.assertIn('验证通过',out.getvalue())
        for name in ('json-language-server','crossdesk'):
            self.assertEqual(out.getvalue().count(name),1)
        self.assertNotIn('providers',out.getvalue())
        self.assertEqual(log.count('[EXIT]'),5)

    def test_live_status_shows_retries_and_installer_percentage_then_clears(self):
        with patch.dict(os.environ, TERM='xterm-256color', COLUMNS='90', NO_COLOR='1'):
            out = TTY()
            renderer = UpgradeOutput(Console(out),'升级 crossdesk')
            renderer.feed('[RETRY] pixi install（2/3）\n')
            renderer.tick(renderer.started + 2)
            renderer.feed('installer:%44.220287\n')
            renderer.tick(renderer.started + 3)
            renderer.finish(0)
            self.assertIn('正在重试 2/3',out.getvalue())
            self.assertIn('安装 44%',out.getvalue())
            self.assertNotIn('\n',out.getvalue())
            self.assertEqual(renderer.drawn,0)

    def test_failing_unlabelled_child_reports_its_last_diagnostic(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = stream_command([sys.executable,'-c','print("broken artifact");raise SystemExit(7)'],
                                  label='example', compact=True)
        self.assertEqual(code,7)
        self.assertIn('broken artifact',out.getvalue())

    def test_partial_trace_and_prompt_are_separated(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory)/'seen'
            class Terminal(io.StringIO):
                def write(self, value):
                    if 'Password: ' in value:
                        marker.touch()
                    return super().write(value)
            script = """import pathlib,sys,time
for part in ('+', ' /path/to/', 'installer_curl.py\\n', 'Password: '):
    sys.stdout.write(part)
    sys.stdout.flush()
    time.sleep(.03)
deadline = time.monotonic()+2
while not pathlib.Path(sys.argv[1]).exists() and time.monotonic()<deadline:
    time.sleep(.02)
sys.exit(0 if pathlib.Path(sys.argv[1]).exists() else 9)
"""
            log = io.StringIO()
            with contextlib.redirect_stdout(Terminal()) as out:
                self.assertEqual(stream_command([sys.executable,'-c',script,str(marker)],
                                                label='fixture',log=log,compact=True), 0)
            self.assertIn('Password:', out.getvalue())
            self.assertNotIn('installer_curl.py', out.getvalue())
            self.assertIn('+ /path/to/installer_curl.py', log.getvalue())

    def test_tty_progress_and_unknown_size_with_or_without_rich(self):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), patch.dict(os.environ, TERM='xterm-256color', COLUMNS='112'):
                os.environ.pop('NO_COLOR', None)
                if fallback:
                    os.environ['NO_COLOR'] = ''
                out = TTY()
                renderer = UpgradeOutput(Console(out))
                renderer.feed('[DOWNLOAD] uv.tar.gz: attempt 2/16, resume 1.0 MiB\n')
                renderer.feed('[DOWNLOAD] progress 1048576/? bytes, 524288 B/s, 1.0s\n')
                self.assertNotIn('%', ANSI.sub('', out.getvalue()))
                renderer.feed('[DOWNLOAD] progress 2097152/4194304 bytes, 524288 B/s, 2.0s\n')
                renderer.feed('[DOWNLOAD] complete 4194304/4194304 bytes, 524288 B/s, 6.0s\n', final=True)
                result = ANSI.sub('', out.getvalue())
                for text in ('50%', '512.0 KiB/s', '4.0 MiB', '剩余 00:04'):
                    self.assertIn(text, result)
                if fallback:
                    self.assertNotIn('\x1b', out.getvalue())
                self.assertIsNone(renderer.task)

    def test_verbose_keeps_command_traces(self):
        with tempfile.TemporaryDirectory() as tmp, patch('os.geteuid',return_value=1000), \
                patch.dict(os.environ, WB_VERBOSE='1'), contextlib.redirect_stdout(io.StringIO()) as out:
            step = dict(component='sample', action='upgrade', command=[sys.executable,'-c','print("+ details")'])
            self.assertEqual(execute([step], REPO, Path(tmp), 'macos'), 0)
            self.assertIn('+ details', out.getvalue())
