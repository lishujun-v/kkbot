"""Shared file formats and size limits. Callers authorize and open each file."""
import json
from pathlib import PurePosixPath

from .html_preview import HTMLPreview
from .presentation_preview import PRESENTATION_LIMIT, PRESENTATION_TYPES, presentation_pdf

IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
               '.webp': 'image/webp', '.gif': 'image/gif', '.avif': 'image/avif', '.bmp': 'image/bmp',
               '.ico': 'image/x-icon', '.svg': 'image/svg+xml'}
PREVIEW_LIMIT = 2 * 1024 * 1024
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


def read_preview(stream, size, relative, *, read_asset=None, max_bytes=None, convert=presentation_pdf):
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix in PRESENTATION_TYPES:
        if max_bytes is not None:
            return None, None, 415
        limit = PRESENTATION_LIMIT
    elif suffix == '.pdf' or (suffix in IMAGE_TYPES and suffix != '.svg'):
        limit = DOCUMENT_LIMIT
    else:
        limit = MEDIA_LIMIT if suffix in MEDIA_TYPES else PREVIEW_LIMIT
    if max_bytes is not None:
        limit = min(limit, max_bytes)
    if size > limit:
        raise PreviewTooLarge(limit)
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise PreviewTooLarge(limit)
    if suffix in PRESENTATION_TYPES:
        return convert(data, suffix), 'application/pdf', 200
    if suffix == '.pdf':
        return (data, 'application/pdf', 200) if data.startswith(b'%PDF-') else (None, None, 415)
    mime = IMAGE_TYPES.get(suffix) or MEDIA_TYPES.get(suffix)
    if mime:
        return data, mime, 200
    if b'\0' in data:
        return None, None, 415
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return None, None, 415
    if read_asset and suffix in {'.html', '.htm', '.xhtml'}:
        rendered = HTMLPreview(relative, read_asset).render(text)
        document = {'source': text}
        if rendered != text:
            document['html'] = rendered
        return json.dumps(document, ensure_ascii=False).encode('utf-8'), 'application/json', 200
    return data, 'text/plain', 200
