"""Recover the managed dashboard without changing DNS settings or the running core."""
from pathlib import Path
import re
import shutil
import uuid

from deck_network import link, write
from mihomo_setup import configuration_lock
from mihomo_updates import prepare_asset


def cache_revision(source, revision):
    updated, count = re.subn(r"const revision = '[a-f0-9]+';",
                            "const revision = '" + revision + "';", source)
    if count != 1:
        raise RuntimeError('Cannot identify dashboard cache migration revision')
    return updated


def dashboard_matches(current, candidate):
    """Compare against freshly verified assets, including the saved DNS snapshot.

    Never trust the installed directory's version name or a patch marker alone:
    the core's UI updater can replace those files in place, sometimes as root.
    """
    try:
        for expected in candidate.rglob('*'):
            if not expected.is_file():
                continue
            relative = expected.relative_to(candidate)
            actual = current / relative
            if relative == Path('config.js'):
                if cache_revision(actual.read_text(), '0') != cache_revision(expected.read_text(), '0'):
                    return False
            elif actual.read_bytes() != expected.read_bytes():
                return False
        return True
    except (OSError, UnicodeError, RuntimeError):
        return False


@configuration_lock
def fix_dashboard(root, system):
    import yaml
    root = Path(root).resolve()
    config_path = root / 'config/mihomo/config.yaml'
    if not config_path.is_file():
        raise RuntimeError('需要已有 Workbench 管理的 Mihomo 配置：' + str(config_path))
    config = yaml.safe_load(config_path.read_text())
    pointer = root / 'apps/metacubexd/current'
    if not isinstance(config, dict) or config.get('external-ui') != str(pointer):
        raise RuntimeError('当前 external-ui 未指向 Workbench 管理的界面，无法自动修复：' + str(pointer))
    if pointer.exists() and not pointer.is_symlink():
        raise RuntimeError('Refusing to replace an unmanaged current directory: ' + str(pointer))

    print('正在校验 MetaCubeXD、DNS 显示兼容层和配置快照…', flush=True)
    # Validate checksum, patch support and snapshot generation before touching
    # current. A cached verified archive also permits repair while offline.
    candidate, version = prepare_asset(root, 'ui', system)
    activated = False
    try:
        matches = dashboard_matches(pointer, candidate)
        # A fresh revision is necessary even when restoring the SAME version:
        # browsers may remember its previous migration while caching a later UI.
        bootstrap = cache_revision((candidate / 'config.js').read_text(), uuid.uuid4().hex)
        write(candidate / 'config.js', bootstrap)
        if matches:
            try:
                write(pointer / 'config.js', bootstrap)
            except PermissionError:
                # Root-owned installed directories can still be repaired by
                # switching the user-owned parent symlink to the fresh assets.
                matches = False
        if matches:
            print('网页和 DNS 配置快照正常；已刷新浏览器缓存修复标记。')
        else:
            link(candidate, pointer, root)
            activated = True
            print('已自动恢复 MetaCubeXD ' + version + ' 兼容版、DNS 配置快照及网页更新保护；旧目录已保留。')
        print('请刷新配置页；若浏览器仍使用旧页面，请强制刷新（macOS：⌘⇧R；其他平台：Ctrl+Shift+R）。')
        print('订阅、内核、节点选择和 DNS 配置保持不变。')
    finally:
        if not activated:
            shutil.rmtree(candidate)


def main():
    """One dashboard entry point for every supported host, independent of services."""
    import argparse
    import os
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, required=True)
    parser.add_argument('--system', choices=('macos', 'steamdeck', 'fedora', 'ubuntu', 'debian'), required=True)
    args = parser.parse_args()
    root = args.prefix.expanduser().resolve()
    os.umask(0o077)
    try:
        import yaml
    except ImportError:
        helper = root / 'data/mihomo-helper-3.12/bin/python'
        if not helper.is_file() or Path(sys.executable) == helper:
            raise RuntimeError('Existing Mihomo YAML runtime is required')
        os.execv(str(helper), [str(helper), '-B', __file__, '--prefix', str(root), '--system', args.system])
    fix_dashboard(root, args.system)
    return 0


if __name__ == '__main__':
    import subprocess
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit('mihomo dashboard repair: ' + str(error))
