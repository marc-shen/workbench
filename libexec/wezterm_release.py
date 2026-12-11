"""Resolve official WezTerm stable assets even when the public API is unavailable."""
from html.parser import HTMLParser
import json
import re
import subprocess
import tempfile
from pathlib import Path

from software import fetch

BASE = 'https://github.com/wezterm/wezterm'
API = 'https://api.github.com/repos/wezterm/wezterm/releases/latest'
TAG = r'[A-Za-z0-9][A-Za-z0-9._+-]*'


class Links(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.sources = []
        self.links = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'include-fragment' and attrs.get('src'):
            self.sources.append(attrs['src'])
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])


def select_assets(release):
    tag = release['tag_name']
    if not re.fullmatch(TAG, tag) or tag.lower() == 'nightly' or release.get('prerelease') or release.get('draft'):
        raise ValueError('WezTerm release must be a stable version')
    assets = {a['name']: a for a in release['assets']}
    names = [n for n in assets if n.endswith('.AppImage') and n + '.sha256' in assets]
    if len(names) != 1:
        raise ValueError('Expected one official WezTerm AppImage and SHA256 pair')
    pair = assets[names[0]], assets[names[0] + '.sha256']
    for asset in pair:
        if '/' in asset['name'] or asset['browser_download_url'] != f'{BASE}/releases/download/{tag}/{asset["name"]}':
            raise ValueError('Unexpected WezTerm asset URL')
    return pair


def from_web(directory):
    directory = Path(directory)
    page = directory / 'release.html'
    fetch(BASE + '/releases/latest', page)
    tags = set()
    for source in Links(page.read_text()).sources:
        match = re.fullmatch(r'(?:https://github.com)?/wezterm/wezterm/releases/expanded_assets/(' + TAG + ')', source)
        if match:
            tags.add(match[1])
    if len(tags) != 1:
        raise ValueError('Cannot identify the official latest WezTerm release')
    tag = tags.pop()
    assets_page = directory / 'assets.html'
    fetch(f'{BASE}/releases/expanded_assets/{tag}', assets_page)
    prefix = f'/wezterm/wezterm/releases/download/{tag}/'
    assets = {}
    for link in Links(assets_page.read_text()).links:
        path = link.removeprefix('https://github.com')
        if path.startswith(prefix):
            name = path[len(prefix):]
            if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', name):
                assets[name] = dict(name=name, browser_download_url='https://github.com' + path)
    release = dict(tag_name=tag, assets=list(assets.values()))
    select_assets(release)
    return release


def latest(metadata):
    metadata = Path(metadata)
    metadata.parent.mkdir(parents=True, exist_ok=True)
    # Keep previously complete metadata until the new source has been validated.
    with tempfile.TemporaryDirectory(prefix='.wezterm-release-', dir=metadata.parent) as temp:
        candidate = Path(temp) / 'release.json'
        try:
            fetch(API, candidate)
            release = json.loads(candidate.read_text())
            select_assets(release)
        except (subprocess.CalledProcessError, ValueError, KeyError, TypeError):
            print('[FALLBACK] GitHub API 不可用；从 WezTerm 官方 Release 网页获取最新稳定版。', flush=True)
            release = from_web(temp)
        candidate.write_text(json.dumps(release) + '\n')
        candidate.replace(metadata)
    return release
