import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'libexec'))
import github_release


class GitHubReleaseTests(unittest.TestCase):
    def test_official_page_keeps_hashes_paired_and_ignores_external_assets(self):
        page = '<include-fragment src="https://github.com/org/app/releases/expanded_assets/v1.2.3">'
        rows = ('<li><a href="/org/app/releases/download/v1.2.3/a.deb">a</a>'
                '<span>sha256:' + 'a'*64 + '</span></li>'
                '<li><a href="https://other.invalid/org/app/releases/download/v1.2.3/b.deb">b</a></li>'
                '<li><a href="/org/app/releases/download/v1.2.3/c.deb">c</a></li>')
        with patch.object(github_release.sp, 'check_output', side_effect=[page, rows]), \
                patch.object(github_release, 'environment', return_value={}):
            release = github_release.from_web('org/app')
        self.assertEqual(release['tag_name'], 'v1.2.3')
        first, second = release['assets']
        self.assertEqual(first['digest'], 'sha256:' + 'a'*64)
        self.assertEqual(second['name'], 'c.deb')
        self.assertNotIn('digest', second)

    def test_ambiguous_or_unrelated_release_is_rejected(self):
        page = '<include-fragment src="/org/app/releases/expanded_assets/v1.2.3">'
        for value in (page + page.replace('1.2.3', '2.0.0'), page.replace('/org/', '/other/')):
            with self.assertRaises(ValueError):
                github_release.stable_tag('org/app', value)
