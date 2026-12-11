import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import wezterm_release as wr

TAG = '20240203-110809-5046fc22'
NAME = f'WezTerm-{TAG}-Ubuntu20.04.AppImage'

def release():
    return dict(tag_name=TAG, assets=[dict(name=n, browser_download_url=f'{wr.BASE}/releases/download/{TAG}/{n}')
                                    for n in (NAME, NAME + '.sha256')])

class WezTermReleaseTests(unittest.TestCase):
    def test_api_failure_uses_official_web_assets_and_atomically_replaces_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'release.json'
            target.write_text('old metadata')
            def fetch(url, path):
                self.assertEqual(target.read_text(), 'old metadata')
                if url == wr.API:
                    raise subprocess.CalledProcessError(22, ['curl'])
                if url.endswith('/latest'):
                    path.write_text(f'<include-fragment src="/wezterm/wezterm/releases/expanded_assets/{TAG}"></include-fragment>')
                else:
                    self.assertEqual(url, f'{wr.BASE}/releases/expanded_assets/{TAG}')
                    path.write_text(''.join(f'<a href="/wezterm/wezterm/releases/download/{TAG}/{n}">asset</a>' for n in (NAME, NAME + '.sha256')))
            with patch.object(wr, 'fetch', side_effect=fetch) as download:
                self.assertEqual(wr.latest(target), release())
            self.assertEqual(download.call_count, 3)
            self.assertEqual(json.loads(target.read_text()), release())

    def test_valid_api_does_not_fetch_web(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'release.json'
            with patch.object(wr, 'fetch', side_effect=lambda url, path: path.write_text(json.dumps(release()))) as download:
                self.assertEqual(wr.latest(target), release())
            self.assertEqual(download.call_count, 1)

    def test_failed_fallback_preserves_previous_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'release.json'
            target.write_text('old metadata')
            def fetch(url, path):
                if url == wr.API:
                    raise subprocess.CalledProcessError(22, ['curl'])
                path.write_text('<html>unavailable</html>')
            with patch.object(wr, 'fetch', side_effect=fetch), self.assertRaises(ValueError):
                wr.latest(target)
            self.assertEqual(target.read_text(), 'old metadata')

    def test_reject_missing_checksum_foreign_urls_and_prereleases(self):
        cases = []
        data = release(); data['assets'].pop(); cases.append(data)
        data = release(); data['assets'][0]['browser_download_url'] = 'https://example.com/file'; cases.append(data)
        data = release(); data['prerelease'] = True; cases.append(data)
        data = release(); data['tag_name'] = '../unsafe'; cases.append(data)
        for data in cases:
            with self.subTest(data=data), self.assertRaises(ValueError):
                wr.select_assets(data)

if __name__ == '__main__':
    unittest.main()
