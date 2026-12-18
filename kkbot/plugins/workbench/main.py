"""Local WebUI workbench, independent of agent runs and tools."""
import asyncio

from aiohttp import web

from ..artifacts.presentation_preview import PresentationPreviewError
from ..base import BuiltinPlugin
from .context import page_context, workspace_context
from .files import PreviewTooLarge, WorkspaceFiles
from .terminal import Terminals

FILE_HEADERS = {
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'none'; sandbox",
}


class Workbench:
    def __init__(self, workspace, resolve_workspace):
        self.files = WorkspaceFiles(workspace.resolve())
        self.terminals = Terminals()
        self.resolve_workspace = resolve_workspace

    def context(self, root, selection, *, page=False):
        try:
            build = page_context if page else workspace_context
            return build(self.files, root, selection)
        except OSError:
            raise ValueError('无法访问所选工作空间内容') from None

    def root(self, request):
        try:
            root = self.resolve_workspace(request.query.get('workdir'))
            if not self.files.permitted(root):
                raise ValueError
            return root
        except (ValueError, OSError, RuntimeError):
            raise web.HTTPBadRequest(text='工作目录不可访问') from None

    @staticmethod
    def check_site(request):
        if request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            raise web.HTTPForbidden()

    async def directory(self, request):
        self.check_site(request)
        root = self.root(request)
        try:
            result = await asyncio.to_thread(self.files.list, root, request.query.get('path', ''))
        except (ValueError, OSError):
            raise web.HTTPNotFound(text='无法读取目录') from None
        return web.json_response(result, headers=FILE_HEADERS)

    async def preview(self, request):
        self.check_site(request)
        root = self.root(request)
        try:
            body, mime, status = await asyncio.to_thread(
                self.files.preview, root, request.query.get('path', ''), embed_assets=request.query.get('assets') == '1')
        except PreviewTooLarge as error:
            raise web.HTTPRequestEntityTooLarge(max_size=error.limit, actual_size=error.limit + 1,
                                                text=str(error)) from None
        except PresentationPreviewError as error:
            return web.Response(status=error.status, text=str(error), headers=FILE_HEADERS)
        except (ValueError, OSError):
            raise web.HTTPNotFound(text='文件不可访问') from None
        if status == 415:
            raise web.HTTPUnsupportedMediaType(text='此文件格式暂不支持预览')
        return web.Response(body=body, content_type=mime, charset='utf-8' if mime == 'text/plain' else None,
                            headers=FILE_HEADERS)

    async def terminal(self, request):
        self.check_site(request)
        if request.headers.get('Origin') != f'http://{request.host}':
            raise web.HTTPForbidden()
        return await self.terminals.connect(request, self.root(request))


class WorkbenchPlugin(BuiltinPlugin):
    name = 'workbench'
    provides = ('web.workbench',)
    allow_head = False
    web_routes = (
        ('GET', '/api/workbench/files', 'web.workbench', 'directory'),
        ('GET', '/api/workbench/preview', 'web.workbench', 'preview'),
        ('GET', '/api/workbench/terminal', 'web.workbench', 'terminal'),
    )

    def __init__(self, config, *, workspace, resolve_workspace):
        super().__init__(config)
        self.service = Workbench(workspace, resolve_workspace)

    def setup(self, ctx):
        ctx.provide('web.workbench', self.service)
        ctx.effect(self.service.terminals.close)
