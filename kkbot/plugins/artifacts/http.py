"""Serve only the recorded version of a file from its original workspace."""
import asyncio
from pathlib import PurePosixPath
from urllib.parse import quote

from aiohttp import web

from .presentation_preview import PresentationPreviewError
from .preview import PreviewTooLarge, read_preview


def recorded_preview(artifacts, workdir, records, path, embed):
    def read_asset(relative, budget):
        if relative not in records:
            return None, None, 404
        with artifacts.open_file(workdir, records[relative]) as (stream, size):
            return read_preview(stream, size, relative, max_bytes=budget)

    with artifacts.open_file(workdir, records[path]) as (stream, size):
        return read_preview(stream, size, path, read_asset=read_asset if embed else None)


async def serve_file(request, artifacts, sessions, resolve_workspace):
    try:
        path = request.query.get('path', '')
        if not path or len(path) > 1024:
            raise KeyError
        workdir, records = sessions.workspace_files(request.match_info['session_id'], request.match_info['run_id'])
        record = records[path]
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
    try:
        if request.query.get('preview') == '1':
            if request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
                raise web.HTTPForbidden()
            try:
                body, mime, status = await asyncio.to_thread(
                    recorded_preview, artifacts, workdir, records, path, request.query.get('assets') == '1')
            except PreviewTooLarge as error:
                return web.json_response({'error': f'{error}，请下载查看'}, status=413, headers=headers)
            except PresentationPreviewError as error:
                return web.json_response({'error': str(error)}, status=error.status, headers=headers)
            if status == 415:
                return web.json_response({'error': '此格式请下载后查看'}, status=status, headers=headers)
            return web.Response(body=body, content_type=mime, headers=headers,
                                charset='utf-8' if mime == 'text/plain' else None)
        with artifacts.open_file(workdir, record) as (stream, size):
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
