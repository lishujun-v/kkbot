"""Convert local image attachments only at the provider boundary."""
import base64
from pathlib import Path

from ..settings.paths import AppPaths

MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}


def _media_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'image/webp'
    return None


def prepare_images(messages, *, vision, upload_root=None):
    """Convert attachment paths in user messages without persisting image bytes."""
    root = Path(upload_root or (AppPaths.default().workspace / 'uploads')).resolve()
    result = []
    for message in messages:
        text = message.get('content')
        if message.get('role') != 'user' or not isinstance(text, str) or '\n\n附件文件路径：\n' not in text:
            result.append(message)
            continue
        paths = []
        for line in text.rsplit('\n\n附件文件路径：\n', 1)[1].splitlines():
            if not line.startswith('- '):
                break
            path = Path(line[2:])
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            resolved = path.resolve()
            if resolved.is_relative_to(root) and resolved != root:
                paths.append(resolved)
        if not paths:
            result.append(message)
            continue
        if not vision:
            result.append({**message, 'content': text + '\n[当前模型未启用图片输入，无法直接看到图片。请不要声称已看过图片；如有合适工具，可尝试处理文件。]'})
            continue
        blocks = [{'type': 'text', 'text': text}]
        for path in paths:
            try:
                if not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
                    raise ValueError('图片文件不存在或超过 20 MB')
                data = path.read_bytes()
            except OSError as exc:
                raise ValueError('无法读取图片附件，请重新上传') from exc
            mime = _media_type(data)
            if not mime:
                raise ValueError('图片格式无效，仅支持 PNG、JPEG、GIF 和 WebP')
            blocks.append({'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')}})
        result.append({**message, 'content': blocks})
    return result
