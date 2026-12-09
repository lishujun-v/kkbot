"""Persist user-selected attachments for agent access."""
import os
import re
import uuid
from pathlib import Path

from aiohttp import web

MAX_FILE_SIZE = 20 * 1024 * 1024


async def save_attachment(request, workspace):
    target = None
    try:
        reader = await request.multipart()
        part = await reader.next()
        if part is None or part.name != 'file' or not part.filename:
            raise ValueError('请选择文件')
        name = re.sub(r'[\x00-\x1f\x7f/\\]', '_', Path(part.filename).name).strip(' .')[:180] or 'attachment'
        directory = workspace / 'uploads' / uuid.uuid4().hex
        directory.mkdir(parents=True, mode=0o700)
        target = directory / name
        size = 0
        with target.open('xb') as stream:
            os.chmod(target, 0o600)
            while chunk := await part.read_chunk():
                size += len(chunk)
                if size > MAX_FILE_SIZE:
                    raise ValueError('单个附件不能超过 20 MB')
                stream.write(chunk)
        if await reader.next() is not None:
            raise ValueError('每次只能上传一个文件')
        return web.json_response({'name': name, 'path': str(target), 'size': size}, status=201)
    except (ValueError, OSError) as exc:
        if target:
            target.unlink(missing_ok=True)
            target.parent.rmdir()
        return web.json_response({'error': str(exc)}, status=400)
