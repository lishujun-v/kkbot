"""Keep pip lookup and missing-dependency guidance scoped to kkbot's Python."""
import os
import re
import shlex
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def local_pip(venv):
    missing = [path.name for path in (venv / 'bin' / 'pip', venv / 'bin' / 'pip3')
               if not (path.is_file() and os.access(path, os.X_OK))]
    if not missing:
        yield None
        return
    with TemporaryDirectory(prefix='kkbot-pip-') as directory:
        directory = Path(directory).resolve()
        for name in missing:
            message = shlex.quote(f'kkbot: {name}: command not found in {venv / "bin"}')
            wrapper = directory / name
            wrapper.write_text(f"#!/bin/sh\nprintf '%s\\n' {message} >&2\nexit 127\n", encoding='utf-8')
            wrapper.chmod(0o700)
        yield directory


def dependency_hint(stdout, stderr, venv):
    output = stderr + '\n' + stdout
    no_command = re.search(r': (?:[^\n:]+: (?:command )?not found|command not found: [^\n]+)$',
                           output, re.MULTILINE)
    no_pip = re.search(r': pip3?: command not found in .+$|: No module named pip$', output, re.MULTILINE)
    no_module = re.search(r'^ModuleNotFoundError: No module named ', output, re.MULTILINE)
    if not (no_command or no_pip or no_module):
        return None
    python = shlex.quote(str(venv / 'bin' / 'python3'))
    install = f'uv pip install --python {python} <包名>'
    if no_pip:
        return f'请用 uv 为 kkbot 安装所需的 Python 包：{install}。无需安装系统 pip。'
    if no_module:
        return f'kkbot 环境 {venv} 缺少模块。若它来自第三方依赖，请确认包名后使用：{install}。'
    return (f'当前环境找不到该命令。若它由 Python 包提供，请确认包名后使用：{install}。'
            '若它是系统工具，请告知用户具体缺少哪个工具，暂停并等待用户决定。')
