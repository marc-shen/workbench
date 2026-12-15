"""Recover official GitHub release metadata when the public API is unavailable."""
import re
import subprocess as sp

from download_network import curl_command, environment


def stable_tag(upstream, page):
    tags = set(re.findall(r'<include-fragment\b[^>]*\bsrc=["\'](?:https://github\.com)?/'
                          + re.escape(upstream) + r'/releases/expanded_assets/([\w.+-]+)["\']', page))
    if len(tags) != 1:
        raise ValueError('无法从官方 Release 页面确定稳定版本')
    return tags.pop()


def assets(upstream, tag, page):
    prefix = f'/{upstream}/releases/download/{tag}/'
    result = []
    for row in re.findall(r'<li\b[^>]*>(.*?)</li>', page, re.S):
        links = re.findall(r'href="(?:https://github\.com)?' + re.escape(prefix) + r'([\w.+-]+)"', row)
        if len(links) != 1:
            continue
        name = links[0]
        asset = dict(name=name, browser_download_url='https://github.com' + prefix + name)
        hashes = set(re.findall(r'>(sha256:[0-9a-f]{64})<', row))
        if len(hashes) == 1:
            asset['digest'] = hashes.pop()
        result.append(asset)
    if not result:
        raise ValueError('官方发布页缺少可识别的安装包')
    return result


def from_web(upstream, root=None):
    print('[FALLBACK] GitHub API 不可用，改用官方发布页：' + upstream, flush=True)
    def get(path):
        return sp.check_output([*curl_command(root), '-fsSL', '--proto', '=https', '--proto-redir', '=https',
                                '--max-time', '45', f'https://github.com/{upstream}/releases/{path}'],
                               text=True, env=environment(root))
    tag = stable_tag(upstream, get('latest'))
    if not re.fullmatch(r'v?[0-9]+(?:\.[0-9]+)+(?:-\d+)?', tag):
        raise ValueError('官方发布页返回了不支持的版本')
    return dict(tag_name=tag, assets=assets(upstream, tag, get('expanded_assets/' + tag)))
