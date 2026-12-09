"""Bounded, read-only workspace navigation without following links."""
import json
import os
import stat
from contextlib import contextmanager

from ..artifacts.http import IMAGE_TYPES, PREVIEW_LIMIT
from ..artifacts.presentation_preview import PRESENTATION_LIMIT, PRESENTATION_TYPES, presentation_pdf
from .html_preview import HTMLPreview

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
MAX_ENTRIES = 1000
MAX_SCAN = 10000
DOCUMENT_LIMIT = 16 * 1024 * 1024
MEDIA_LIMIT = 32 * 1024 * 1024
MEDIA_TYPES = {
    '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.flac': 'audio/flac',
    '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.oga': 'audio/ogg', '.opus': 'audio/ogg',
    '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm',
    '.ogg': 'audio/ogg', '.ogv': 'video/ogg', '.mov': 'video/quicktime',
}


class PreviewTooLarge(ValueError):
    def __init__(self, limit):
        self.limit = limit
        super().__init__(f'文件超过 {limit // (1024 * 1024)} MB 预览上限')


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
        suffix = target.suffix.lower()
        if suffix in PRESENTATION_TYPES:
            if max_bytes is not None:
                return None, None, 415
            limit = PRESENTATION_LIMIT
        elif suffix == '.pdf':
            limit = DOCUMENT_LIMIT
        else:
            limit = MEDIA_LIMIT if suffix in MEDIA_TYPES else PREVIEW_LIMIT
        if max_bytes is not None:
            limit = min(limit, max_bytes)
        with open_directory(target.parent) as parent:
            fd = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise FileNotFoundError
            if info.st_size > limit:
                raise PreviewTooLarge(limit)
            data = file.read(limit + 1)
        if len(data) > limit:
            raise PreviewTooLarge(limit)
        if suffix in PRESENTATION_TYPES:
            return presentation_pdf(data, suffix), 'application/pdf', 200
        if suffix == '.pdf':
            return (data, 'application/pdf', 200) if data.startswith(b'%PDF-') else (None, None, 415)
        mime = IMAGE_TYPES.get(suffix) or MEDIA_TYPES.get(suffix)
        if suffix == '.svg':
            mime = 'image/svg+xml'
        if mime:
            return data, mime, 200
        if b'\0' not in data:
            try:
                text = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                pass
            else:
                if embed_assets and suffix in {'.html', '.htm', '.xhtml'}:
                    renderer = HTMLPreview(relative, lambda path, budget: self.preview(root, path, max_bytes=budget))
                    rendered = renderer.render(text)
                    document = {'source': text}
                    if rendered != text:
                        document['html'] = rendered
                    return json.dumps(document, ensure_ascii=False).encode('utf-8'), 'application/json', 200
                return data, 'text/plain', 200
        return None, None, 415
