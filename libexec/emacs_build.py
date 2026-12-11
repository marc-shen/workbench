"""Reuse a verified Emacs build when the requested stable recipe is unchanged."""
import json
import os
from pathlib import Path
import subprocess

# Increment for build-environment changes not represented by configure flags.
# Version 1 also describes the receipts written before reuse was implemented.
RECIPE = 1


def configure_flags(dependencies):
    flags = ['--without-pgtk', '--with-x-toolkit=gtk3', '--with-modules',
             '--with-tree-sitter', '--with-gnutls', '--without-compress-install']
    if dependencies == 'pixi':
        flags += ['--without-native-compilation', '--without-xpm', '--without-selinux',
                  '--without-libsystemd', '--without-gpm', '--without-mailutils']
    else:
        flags += ['--with-native-compilation=aot']
    return flags


def rebuild_reason(root, version, dependencies, host_platform, source_commit=None):
    app = Path(root) / 'apps/emacs/current'
    try:
        record = json.loads((app / 'receipt.json').read_text())
        if not isinstance(record, dict):
            return '安装记录格式无效'
        expected = dict(name='emacs', version=version, backend='source',
                        dependencies=dependencies, platform=host_platform, source_commit=source_commit)
        if any(record.get(key) != value for key, value in expected.items()):
            return '版本、平台、依赖方式或源码发生变化'
        if record.get('build_recipe', 1) != RECIPE:
            return '构建方式发生变化'
        options = record.get('configure', [])
        if not isinstance(options, list) or not all(isinstance(option, str) for option in options):
            return '构建选项记录无效'
        if [option for option in options if not option.startswith('--prefix=')] != configure_flags(dependencies):
            return '构建选项发生变化'
        if [option for option in options if option.startswith('--prefix=')] != ['--prefix=' + str(app.resolve())]:
            return '安装目录与构建前缀不一致'
        for command in ('emacs', 'emacsclient', 'etags', 'ebrowse'):
            for folder in ('bin', 'launch'):
                if not (app / folder / command).is_file() or not os.access(app / folder / command, os.X_OK):
                    return '已安装程序缺失或不可执行'
        result = subprocess.run([str(app / 'launch/emacs'), '--batch', '-Q', '--eval', '(princ emacs-version)'],
                                capture_output=True, text=True, timeout=30)
        if result.returncode or result.stdout.strip() != version:
            return '已安装 Emacs 未通过启动与版本检查'
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return '安装记录缺失或程序无法验证'
    return None
