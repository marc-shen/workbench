import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import unittest

REPO = Path(__file__).resolve().parents[1]
PAYLOAD = b'installer-download-fixture\n' * 4096


@unittest.skipUnless(shutil.which('curl'), 'curl is required')
class InstallerCurlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.requests = []
        self.fail_transfer = True
        self.statuses = []
        self.interruptions = []
        self.payload = PAYLOAD
        self.slow = False
        test = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                requested = self.headers.get('Range')
                test.requests.append(requested)
                if test.statuses:
                    status = test.statuses.pop(0)
                    self.send_response(status)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                start = int(requested.split('=')[1].split('-')[0]) if requested else 0
                body = test.payload[start:]
                self.send_response(206 if requested else 200)
                self.send_header('Content-Length', str(len(body)))
                if requested:
                    self.send_header('Content-Range', f'bytes {start}-{len(test.payload)-1}/{len(test.payload)}')
                self.end_headers()
                limit = test.interruptions.pop(0) if test.interruptions else 1024 if test.fail_transfer else None
                if test.slow and requested:
                    self.wfile.write(body[:4096])
                    self.wfile.flush()
                    time.sleep(.85)
                    body = body[4096:]
                self.wfile.write(body[:limit])
                self.wfile.flush()
                self.close_connection = True
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'http://127.0.0.1:{self.server.server_port}/asset.gz'

    def call(self, *args, attempts=1):
        code = ('import sys; from pathlib import Path; from installer_curl import transfer; '
                f'sys.exit(transfer(sys.argv[1],Path(sys.argv[2]),sys.argv[3:],attempts={attempts},pause=0))')
        return subprocess.run([sys.executable, '-B', '-c', code, shutil.which('curl'),
                               str(self.root / 'cache'), '-fsSL', *args, self.url],
                              env=dict(os.environ, PYTHONPATH=str(REPO / 'libexec'), NO_PROXY='127.0.0.1'),
                              capture_output=True, timeout=15)

    def test_live_resume_reports_whole_size_not_remaining_response_length(self):
        output = self.root/'asset.gz'
        self.interruptions = [1024]
        self.fail_transfer = False
        self.slow = True
        with patch.dict(os.environ, WORKBENCH_DOWNLOAD_PROGRESS='1'):
            result = self.call('-o', str(output), attempts=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_bytes(), PAYLOAD)
        self.assertEqual(result.stdout, b'')
        self.assertEqual(self.requests, [None, 'bytes=1024-'])
        self.assertIn(f'progress 5120/{len(PAYLOAD)} bytes'.encode(), result.stderr)
        self.assertIn(f'complete {len(PAYLOAD)}/{len(PAYLOAD)} bytes'.encode(), result.stderr)

    def test_progress_survives_more_than_four_connections(self):
        output = self.root / 'asset.gz'
        self.payload = PAYLOAD * 12
        self.interruptions = [262144, 0, 0, 262144, 262144]
        self.fail_transfer = False
        result = self.call('-o', str(output), attempts=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.requests, [None, 'bytes=262144-', 'bytes=262144-',
                                        'bytes=262144-', 'bytes=524288-', 'bytes=786432-'])
        self.assertEqual(output.read_bytes(), self.payload)

    def test_stalled_resume_stops_after_four_failures_and_retains_progress(self):
        output = self.root / 'asset.gz'
        self.payload = PAYLOAD * 4
        self.interruptions = [262144, 0, 0, 0, 0]
        result = self.call('-o', str(output), attempts=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.requests), 5)
        self.assertFalse(output.exists())
        self.assertEqual(next((self.root / 'cache').glob('*.part')).stat().st_size, 262144)

    def test_forbidden_is_not_retried_and_does_not_replace_metadata(self):
        self.statuses = [403] * 4
        output = self.root / 'release.json'
        output.write_bytes(b'previous metadata')
        result = self.call('-o', str(output), attempts=4)
        self.assertEqual(result.returncode, 22)
        self.assertEqual(len(self.requests), 1)
        self.assertIn(b'HTTP 403', result.stderr)
        self.assertEqual(output.read_bytes(), b'previous metadata')

    def test_server_error_is_retried(self):
        self.statuses = [503]
        self.fail_transfer = False
        result = self.call(attempts=4)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, PAYLOAD)
        self.assertEqual(len(self.requests), 2)

    def test_unsatisfiable_range_restarts_download(self):
        output = self.root / 'asset.gz'
        self.call('-o', str(output))
        self.statuses = [416]
        self.fail_transfer = False
        result = self.call('-o', str(output), attempts=4)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.requests, [None, 'bytes=1024-', None])
        self.assertEqual(output.read_bytes(), PAYLOAD)

    def test_partial_file_survives_failure_and_next_invocation_resumes_exact_bytes(self):
        output = self.root / 'asset.gz'
        output.write_bytes(b'previous complete installation')
        first = self.call('-o', str(output))
        self.assertEqual(first.returncode, 18, first.stderr)
        self.assertEqual(output.read_bytes(), b'previous complete installation')
        part = next((self.root / 'cache').glob('*.part'))
        self.assertEqual(part.stat().st_size, 1024)
        self.fail_transfer = False
        second = self.call('-o', str(output))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.requests, [None, 'bytes=1024-'])
        self.assertEqual(hashlib.sha256(output.read_bytes()).digest(), hashlib.sha256(PAYLOAD).digest())
        self.assertFalse(part.exists())

    def test_failed_stdout_is_not_published_as_corrupt_metadata(self):
        first = self.call()
        self.assertEqual(first.returncode, 18, first.stderr)
        self.assertEqual(first.stdout, b'')
        self.fail_transfer = False
        second = self.call()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, PAYLOAD)
        self.assertEqual(self.requests, [None, None])

    def test_common_fetch_resumes_ollama_zstd_and_publishes_only_complete_bytes(self):
        output = self.root / 'ollama-linux-amd64.tar.zst'
        output.write_bytes(b'previous verified archive')
        partial = output.with_name(output.name + '.download')
        # Exercise the actual software.fetch -> adapter -> curl process chain.
        command = [sys.executable, '-B', '-c',
                   'import sys; from pathlib import Path; from software import fetch; fetch(sys.argv[1],Path(sys.argv[2]))',
                   self.url.replace('/asset.gz', '/ollama-linux-amd64.tar.zst'), str(output)]
        env = dict(os.environ, PYTHONPATH=str(REPO / 'libexec'), SOFTWARE_HOME=str(self.root), NO_PROXY='127.0.0.1')
        first = subprocess.run(command, env=env, capture_output=True, timeout=20)
        self.assertNotEqual(first.returncode, 0)
        self.assertEqual(output.read_bytes(), b'previous verified archive')
        offset = partial.stat().st_size
        self.assertGreater(offset, 0)
        self.fail_transfer = False
        second = subprocess.run(command, env=env, capture_output=True, timeout=20)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.requests[-1], f'bytes={offset}-')
        self.assertEqual(output.read_bytes(), PAYLOAD)
        self.assertFalse(partial.exists())
