"""Bounded, read-only workspace navigation without following links."""
import os
import stat
from contextlib import contextmanager

from ..artifacts.presentation_preview import presentation_pdf
from ..artifacts.preview import DOCUMENT_LIMIT, MEDIA_LIMIT, PreviewTooLarge, read_preview

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
MAX_ENTRIES = 1000
MAX_SCAN = 10000


def visible(name):
    return bool(name) and not name.startswith('.') and name not in {'node_modules', '__pycache__'} and all(
        ord(char) >= 32 and ord(char) != 127 and not 0xD800 <= ord(char) <= 0xDFFF for char in name
    )


@contextmanager
def open_directory(path):
    fd = os.open(path.anchor, DIR_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


class WorkspaceFiles:
    def __init__(self, workspace):
        self.private = {workspace / 'sessions', workspace / 'uploads'}

    def permitted(self, target):
        return not any(target.is_relative_to(path) for path in self.private)

    def target(self, root, relative):
        if len(relative) > 4096 or (relative and not all(visible(part) for part in relative.split('/'))):
            raise ValueError('文件路径无效')
        target = root / relative
        if not self.permitted(target):
            raise FileNotFoundError
        return target

    def list(self, root, relative):
        directory = self.target(root, relative)
        entries = []
        incomplete = False
        with open_directory(directory) as fd, os.scandir(fd) as scan:
            for index, entry in enumerate(scan):
                if index >= MAX_SCAN or len(entries) >= MAX_ENTRIES:
                    incomplete = True
                    break
                if not visible(entry.name) or not self.permitted(directory / entry.name):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISDIR(info.st_mode):
                    entries.append({'name': entry.name, 'type': 'directory'})
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    entries.append({'name': entry.name, 'type': 'file'})
        entries.sort(key=lambda entry: (entry['type'] != 'directory', entry['name'].casefold(), entry['name']))
        return {'root': str(root), 'entries': entries, 'incomplete': incomplete}

    def preview(self, root, relative, *, embed_assets=False, max_bytes=None):
        if not relative:
            raise ValueError('请选择一个文件')
        target = self.target(root, relative)

        def read_asset(path, budget):
            return self.preview(root, path, max_bytes=budget)

        with open_directory(target.parent) as parent:
            fd = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise FileNotFoundError
            return read_preview(file, info.st_size, relative, max_bytes=max_bytes, convert=presentation_pdf,
                                read_asset=read_asset if embed_assets else None)
