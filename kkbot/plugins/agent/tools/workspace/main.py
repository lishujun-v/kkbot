"""Workspace directory listing and bounded UTF-8 file editing tools."""
import asyncio
import os
import stat
from pathlib import Path

from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT

MAX_BYTES = 1024 * 1024
IGNORED = {'.git', '.venv', 'node_modules', '__pycache__', 'sessions'}


def _parts(path, *, directory=False):
    value = Path(path)
    if value.is_absolute() or '..' in value.parts or (value.parts and value.parts[0].casefold() == 'sessions'):
        raise ValueError('Choose a relative workspace path outside sessions/')
    if not value.parts and not directory:
        raise ValueError('A file path is required')
    return value.parts


def _directory(root, parts):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _list(root, path, limit):
    fd = _directory(root, _parts(path, directory=True))
    try:
        entries = []
        with os.scandir(fd) as scan:
            for entry in scan:
                if entry.name.casefold() in IGNORED:
                    continue
                kind = 'directory' if entry.is_dir(follow_symlinks=False) else ('file' if entry.is_file(follow_symlinks=False) else 'other')
                entries.append({'name': entry.name, 'type': kind})
        entries.sort(key=lambda item: item['name'].casefold())
        return {'entries': entries[:limit], 'truncated': len(entries) > limit}
    finally:
        os.close(fd)


def _write(root, path, content):
    parts = _parts(path)
    data = content.encode('utf-8')
    if len(data) > MAX_BYTES:
        raise ValueError('File exceeds 1 MiB limit')
    parent = _directory(root, parts[:-1])
    try:
        fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=parent)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
    finally:
        os.close(parent)
    return {'path': path, 'bytes_written': len(data)}


def _edit(root, path, old_text, new_text):
    parts = _parts(path)
    if not old_text:
        raise ValueError('old_text must not be empty')
    parent = _directory(root, parts[:-1])
    try:
        fd = os.open(parts[-1], os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'r+b') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise ValueError('Expected a regular file no larger than 1 MiB')
            raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError('File exceeds 1 MiB limit')
            text = raw.decode('utf-8')
            if text.count(old_text) != 1:
                raise ValueError('old_text must match exactly once')
            updated = text.replace(old_text, new_text, 1).encode('utf-8')
            if len(updated) > MAX_BYTES:
                raise ValueError('File exceeds 1 MiB limit')
            stream.seek(0)
            stream.write(updated)
            stream.truncate()
    finally:
        os.close(parent)
    return {'path': path, 'bytes_written': len(updated)}


class WorkspaceToolPlugin(BuiltinPlugin):
    name = 'workspace-tools'
    inject = ('tool.registry', ENVIRONMENT)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        registry = ctx.get('tool.registry')

        async def list_dir(path='.', limit=200):
            return await asyncio.to_thread(_list, config.workdir, path, limit)

        async def write_file(path, content):
            return await asyncio.to_thread(_write, config.workdir, path, content)

        async def edit_file(path, old_text, new_text):
            return await asyncio.to_thread(_edit, config.workdir, path, old_text, new_text)

        path = {'type': 'string', 'minLength': 1, 'description': 'Relative path in the current workspace'}
        specs = [
            ('list_dir', 'List entries in a workspace directory.', {'path': path, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 1000}}, [], list_dir),
            ('write_file', 'Create a new UTF-8 file in the workspace; existing files are never overwritten.', {'path': path, 'content': {'type': 'string'}}, ['path', 'content'], write_file),
            ('edit_file', 'Replace one exact, unique text match in an existing UTF-8 workspace file.', {'path': path, 'old_text': {'type': 'string', 'minLength': 1}, 'new_text': {'type': 'string'}}, ['path', 'old_text', 'new_text'], edit_file),
        ]
        for name, description, properties, required, handler in specs:
            ctx.effect(registry.register(name, description, {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False},
                                         handler, parallel_safe=name == 'list_dir'))
