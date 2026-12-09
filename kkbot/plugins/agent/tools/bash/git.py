"""Expose installed macOS Git without invoking Apple's installation launcher."""
import os
import shlex
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


def _installed_git():
    developer_dirs = []
    try:
        selected = subprocess.run(
            ['/usr/bin/xcode-select', '-p'], capture_output=True, text=True,
            timeout=1, check=True,
        ).stdout.strip()
        if Path(selected).is_absolute():
            developer_dirs.append(Path(selected))
    except (OSError, subprocess.SubprocessError):
        pass
    developer_dirs.extend((
        Path('/Library/Developer/CommandLineTools'),
        Path('/Applications/Xcode.app/Contents/Developer'),
    ))
    for directory in developer_dirs:
        candidate = (directory / 'usr/bin/git').resolve()
        if candidate != Path('/usr/bin/git') and candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


@contextmanager
def macos_git():
    if sys.platform != 'darwin':
        yield None, None
        return
    executable = _installed_git()
    with TemporaryDirectory(prefix='kkbot-git-') as directory:
        wrapper = Path(directory).resolve() / 'git'
        if executable is None:
            body = "printf '%s\\n' 'kkbot 找不到已安装的 Git；请在系统终端检查 Xcode 或 Command Line Tools。' >&2\nexit 127\n"
        else:
            body = f'exec {shlex.quote(str(executable))} "$@"\n'
        wrapper.write_text('#!/bin/sh\n' + body, encoding='utf-8')
        wrapper.chmod(0o700)
        yield wrapper, executable
