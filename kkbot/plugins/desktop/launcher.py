"""Electron owns the backend lifetime. Pipes never carry UI requests."""
import asyncio
import json
import secrets
import sys

from aiohttp import web


class DesktopSession:
    def __init__(self):
        self.session = secrets.token_urlsafe(32)

    def configure(self, app):
        @web.middleware
        async def authenticate(request, handler):
            cookie = f'kkbot_{request.transport.get_extra_info("sockname")[1]}'
            if request.path.startswith('/api/'):
                value = request.cookies.get(cookie, '')
                if not secrets.compare_digest(value.encode(), self.session.encode()):
                    raise web.HTTPUnauthorized(text='请从应用程序打开 kkbot。')
            return await handler(request)

        app.middlewares.append(authenticate)

    async def ready(self, url):
        # Only Electron reads this pipe. Never log the session or put it in a URL.
        print('KKBOT_READY ' + json.dumps(dict(url=url, session=self.session)), flush=True)
        # EOF also covers a crashed host. The parent holds stdin until quit.
        await asyncio.to_thread(sys.stdin.buffer.read, 1)


async def launch(server, port):
    if sys.stdin.isatty() or sys.stdout.isatty():
        raise RuntimeError('请从 Electron 启动桌面服务')
    session = DesktopSession()
    await server(port, configure=session.configure, on_ready=session.ready)
