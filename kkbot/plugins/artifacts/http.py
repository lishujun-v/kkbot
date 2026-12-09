"""Serve only the recorded version of a file from its original workspace."""
import asyncio
from pathlib import PurePosixPath
from urllib.parse import quote

from aiohttp import web

from .presentation_preview import PRESENTATION_LIMIT, PRESENTATION_TYPES, PresentationPreviewError, presentation_pdf

IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
               '.webp': 'image/webp', '.gif': 'image/gif', '.avif': 'image/avif', '.bmp': 'image/bmp'}
PREVIEW_LIMIT = 2 * 1024 * 1024
PREVIEW_TEXT_SAMPLE = 8192


async def serve_file(request, artifacts, sessions, resolve_workspace):
    try:
        path = request.query.get('path', '')
        if not path or len(path) > 1024:
            raise KeyError
        workdir, record = sessions.workspace_file(request.match_info['session_id'],
                                                  request.match_info['run_id'], path)
        if not workdir:
            raise KeyError
        recorded_directory = workdir
        workdir = resolve_workspace(recorded_directory)
        if str(workdir) != recorded_directory:
            raise KeyError
    except (KeyError, ValueError):
        return web.json_response({'error': '文件不在可访问的任务工作区中'}, status=404)

    headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
               'Content-Security-Policy': "default-src 'none'; sandbox"}
    response = None
    suffix = PurePosixPath(path).suffix.lower()
    try:
        with artifacts.open_file(workdir, record) as (stream, size):
            if request.query.get('preview') == '1':
                if suffix in PRESENTATION_TYPES:
                    if request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
                        raise web.HTTPForbidden()
                    if size > PRESENTATION_LIMIT:
                        return web.json_response({'error': '演示文稿超过 16 MB，请下载查看'}, status=413)
                    data = stream.read(PRESENTATION_LIMIT + 1)
                    if len(data) > PRESENTATION_LIMIT:
                        return web.json_response({'error': '演示文稿超过 16 MB，请下载查看'}, status=413)
                    try:
                        pdf = await asyncio.to_thread(presentation_pdf, data, suffix)
                    except PresentationPreviewError as error:
                        return web.json_response({'error': str(error)}, status=error.status, headers=headers)
                    return web.Response(body=pdf, content_type='application/pdf', headers=headers)
                if size > PREVIEW_LIMIT:
                    return web.json_response({'error': '文件超过 2 MB，请下载查看'}, status=413)
                mime = IMAGE_TYPES.get(suffix)
                data = stream.read(PREVIEW_LIMIT + 1)
                if len(data) > PREVIEW_LIMIT:
                    return web.json_response({'error': '文件超过 2 MB，请下载查看'}, status=413)
                if mime:
                    return web.Response(body=data, content_type=mime, headers=headers)
                if b'\x00' not in data[:PREVIEW_TEXT_SAMPLE]:
                    try:
                        return web.Response(text=data.decode('utf-8'), content_type='text/plain', headers=headers)
                    except UnicodeDecodeError:
                        pass
                return web.json_response({'error': '此格式请下载后查看'}, status=415)
            headers['Content-Type'] = 'application/octet-stream'
            filename = quote(PurePosixPath(path).name, safe='')
            headers['Content-Disposition'] = "attachment; filename*=UTF-8''" + filename
            response = web.StreamResponse(headers=headers)
            await response.prepare(request)
            while size and (chunk := stream.read(min(size, 256 * 1024))):
                await response.write(chunk)
                size -= len(chunk)
            return response
    except OSError:
        if response is not None and response.prepared:
            raise
        return web.json_response({'error': '文件已移动、删除或发生变化，当前记录无法打开'}, status=404)
