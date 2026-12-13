"""Git snapshots and acceptance operations owned by the host."""
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path

GIT_OPTIONS = ('-c', 'core.hooksPath=' + os.devnull, '-c', 'commit.gpgSign=false',
               '-c', 'user.name=KKBot', '-c', 'user.email=kkbot@localhost')


class GitConflict(ValueError):
    pass


def git(directory, *args, input=None, check=True):
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env['GIT_TERMINAL_PROMPT'] = '0'
    result = subprocess.run(['git', *GIT_OPTIONS, '-C', str(directory), *args], env=env,
                            text=True, encoding='utf-8', errors='replace', input=input,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
    if not check:
        return result
    if result.returncode:
        raise GitConflict((result.stderr or result.stdout or 'Git 操作失败').strip()[-4000:])
    return result.stdout.rstrip('\n')


def git_target(directory, branch=None):
    repo = Path(git(directory, 'rev-parse', '--show-toplevel')).resolve()
    if not (repo / 'kkbot' / 'cli.py').is_file() or not (repo / 'webui' / 'index.html').is_file():
        raise ValueError('请选择 KKBot 源码仓库')
    branch = branch or git(repo, 'branch', '--show-current')
    if not branch:
        raise ValueError('请指定目标分支')
    ref = 'refs/heads/' + branch
    git(repo, 'check-ref-format', ref)
    return repo, branch, git(repo, 'rev-parse', '--verify', ref)


def checkout(repo, directory, revision):
    directory.parent.mkdir(parents=True, exist_ok=True)
    git(repo, 'worktree', 'add', '--quiet', '--detach', '--', str(directory), revision)


def remove_checkout(repo, directory, *, force=False):
    git(repo, 'worktree', 'remove', *(['--force'] if force else []), '--', str(directory))


@contextmanager
def temporary_checkout(repo, directory, revision):
    checkout(repo, directory, revision)
    try:
        yield directory
    finally:
        remove_checkout(repo, directory, force=True)


def snapshot(directory, base, parent, ref, title, summary):
    if git(directory, 'rev-parse', 'HEAD') != parent:
        raise GitConflict('执行工作区的 HEAD 已变更，保留工作区供检查')
    git(directory, 'add', '-A', '--', '.')
    tree = git(directory, 'write-tree')
    if tree == git(directory, 'rev-parse', parent + '^{tree}'):
        return None
    if tree == git(directory, 'rev-parse', base + '^{tree}'):
        raise GitConflict('本次修改已回到任务基线，没有可验收的改动')
    commit = git(directory, 'commit-tree', tree, '-p', parent, input=f'{title}\n\n{summary}\n')
    git(directory, 'update-ref', ref, commit)
    return commit


def candidate_diff(repo, version):
    return git(repo, '--no-pager', 'diff', '--no-ext-diff', '--no-textconv',
               version['base'], version['commit'])[:150000]


def _find_operation(repo, ref, marker):
    return git(repo, 'log', '-1', '--format=%H', '--fixed-strings', f'--grep={marker}', ref)


def _advance(repo, ref, expected, commit):
    # Worktrees checking out the target need their index and files advanced too.
    worktrees = git(repo, 'worktree', 'list', '--porcelain', '-z').split('\0\0')
    for entry in worktrees:
        fields = entry.split('\0')
        if 'branch ' + ref not in fields:
            continue
        directory = Path(fields[0].removeprefix('worktree '))
        if git(directory, 'rev-parse', 'HEAD') != expected:
            raise GitConflict('目标分支工作区已更新，请检查后重试')
        git(directory, 'merge', '--ff-only', '--no-edit', '--no-autostash', commit)
        return
    git(repo, 'update-ref', ref, commit, expected)


def apply_version(repo, branch, directory, version, title, marker, integration_ref, *, revert=False):
    ref = 'refs/heads/' + branch
    if existing := _find_operation(repo, ref, marker):
        return 'applied', existing, None
    head = git(repo, 'rev-parse', '--verify', ref)
    summary = version['summary']
    if revert:
        accepted = version['accepted']
        if git(repo, 'merge-base', '--is-ancestor', accepted, head, check=False).returncode:
            raise GitConflict('目标分支中找不到该正式提交')
        with temporary_checkout(repo, directory, head) as worktree:
            git(worktree, 'revert', '--no-commit', accepted)
            tree = git(worktree, 'write-tree')
        message = f'回退：{title}\n\nReverts {accepted}.\n\n{marker}\n'
    else:
        candidate, base = version['commit'], version['base']
        candidate_tree = git(repo, 'rev-parse', candidate + '^{tree}')
        if head == base:
            tree = candidate_tree
        else:
            patch = git(repo, 'diff', '--binary', '--full-index', '--no-ext-diff', '--no-textconv', base, candidate)
            with temporary_checkout(repo, directory, head) as worktree:
                git(worktree, 'apply', '--3way', '--index', '-', input=patch + '\n')
                tree = git(worktree, 'write-tree')
            if tree == git(repo, 'rev-parse', head + '^{tree}'):
                raise GitConflict('目标分支已有这些改动')
            if tree != candidate_tree:
                integrated = git(repo, 'commit-tree', tree, '-p', head, input=f'整合：{title}\n\n{summary}\n')
                git(repo, 'update-ref', integration_ref, integrated)
                return 'review', integrated, head
        message = f'{title}\n\n{summary}\n\nCandidate: {candidate}\n{marker}\n'
    if tree == git(repo, 'rev-parse', head + '^{tree}'):
        raise GitConflict('目标分支没有需要提交的改动')
    commit = git(repo, 'commit-tree', tree, '-p', head, input=message)
    _advance(repo, ref, head, commit)
    return 'applied', commit, None
