"""Directory listing used by the local project picker."""
from pathlib import Path


def list_directories(path: str | None = None, show_hidden: bool = False) -> dict:
    candidate = Path(path).expanduser() if path else Path.home()
    if not candidate.is_absolute():
        raise ValueError('请输入绝对路径')
    directory = candidate.resolve(strict=True)
    if not directory.is_dir():
        raise ValueError('请选择文件夹')
    entries = sorted(
        (entry for entry in directory.iterdir() if (show_hidden or not entry.name.startswith('.')) and entry.is_dir()),
        key=lambda entry: entry.name.casefold(),
    )
    return {'path': str(directory), 'parent': str(directory.parent) if directory != directory.parent else None,
            'directories': [{'name': entry.name, 'path': str(entry)} for entry in entries]}


def create_directory(path: str, name: str) -> dict:
    """Create one child directory inside an existing, absolute parent directory."""
    if not isinstance(path, str) or not path or not Path(path).is_absolute():
        raise ValueError('请选择有效的父目录')
    if (not isinstance(name, str) or not name.strip() or name != name.strip()
            or name in ('.', '..') or '/' in name or '\x00' in name):
        raise ValueError('请输入有效的文件夹名称，名称不能包含 / 或首尾空格')
    parent = Path(path).resolve(strict=True)
    if not parent.is_dir():
        raise ValueError('父目录不存在或不是文件夹')
    directory = parent / name
    try:
        directory.mkdir()
    except FileExistsError as exc:
        raise ValueError('该名称已存在，请换一个名称') from exc
    return {'path': str(directory)}
