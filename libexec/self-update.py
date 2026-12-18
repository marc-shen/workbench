#!/usr/bin/env python3
"""Fast-forward the checkout used by this Workbench entry point."""
from pathlib import Path
import subprocess as sp
import sys
import time
from download_network import transport_error

REPO = Path(__file__).resolve().parents[1]


def git(repo, *args):
    result = sp.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Git 命令失败：' + ' '.join(args))
    return result.stdout.strip()


def checkout(repo):
    if not (repo / '.git').exists():
        raise RuntimeError('self-upgrade 需要 Git 检出目录；当前为源码包，请使用 git clone 安装 Workbench。')
    if Path(git(repo, 'rev-parse', '--show-toplevel')).resolve() != repo.resolve():
        raise RuntimeError('当前 Workbench 目录不是 Git 仓库根目录，停止更新。')
    for operation in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer'):
        path = Path(git(repo, 'rev-parse', '--git-path', operation))
        if (path if path.is_absolute() else repo / path).exists():
            raise RuntimeError('仓库中有未完成的 Git 操作，请先完成或中止，再运行 wb self-upgrade。')
    if git(repo, 'status', '--porcelain', '--untracked-files=all'):
        raise RuntimeError('Workbench 有本地未提交修改或未跟踪文件，请先提交或移至仓库外，再运行 wb self-upgrade；不会自动 stash 或 reset。')
    try:
        branch = git(repo, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    except RuntimeError as error:
        raise RuntimeError('当前处于 detached HEAD，请先切换到有上游分支的本地分支。') from error
    try:
        upstream = git(repo, 'rev-parse', '--abbrev-ref', '@{upstream}')
    except RuntimeError as error:
        raise RuntimeError('当前分支未配置可用上游，请先用 git branch --set-upstream-to=<remote>/<branch> 配置。') from error
    return branch, upstream, git(repo, 'rev-parse', 'HEAD')


def update(repo):
    branch, upstream, before = checkout(repo)
    print('仓库：' + str(repo), flush=True)
    print(f'更新：{branch} ← {upstream}（仅快进）', flush=True)
    # Explicit flags override user pull.rebase/merge.autoStash preferences.
    # No reset, stash, rebase, or automatic merge commit is performed.
    for attempt in range(3):
        if attempt:
            print(f'[RETRY] Git 网络中断，重试拉取（{attempt+1}/3）', flush=True)
            time.sleep(attempt)
            # A pull may have partially succeeded, or a user may have edited
            # the checkout while Git was waiting for the remote.
            if checkout(repo) != (branch, upstream, before):
                raise RuntimeError('拉取期间仓库状态发生变化，已停止重试。')
        result = sp.run(['git', '-C', str(repo), 'pull', '--ff-only', '--no-rebase',
                         '--no-autostash', '--no-recurse-submodules'], stderr=sp.PIPE, text=True)
        if result.stderr:
            print(result.stderr, end='', file=sys.stderr, flush=True)
        if not result.returncode or not transport_error(result.stderr):
            break
    if result.returncode:
        raise RuntimeError('拉取失败。请检查上方 Git 提示中的网络、认证或分支分叉问题；解决后重跑 wb self-upgrade。')
    after = git(repo, 'rev-parse', 'HEAD')
    if before == after:
        print('[OK] 已包含上游更新：' + after[:12])
    else:
        print(f'[OK] Workbench 已更新：{before[:12]} → {after[:12]}；下次 wb 命令即使用更新后的代码。')
    return 0


if __name__ == '__main__':
    try:
        if sys.argv[1:] != ['upgrade']:
            raise RuntimeError('用法：wb self-upgrade [--plan]')
        raise SystemExit(update(REPO))
    except (RuntimeError, OSError) as error:
        print('self-upgrade: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
