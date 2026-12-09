"""Dispatch a preview scenario to the WebUI connection that started the run."""
import asyncio
from dataclasses import dataclass
from uuid import uuid4

from ...base import BuiltinPlugin
from ..main import APP_CATALOG
from ..catalog import ManifestError

PREVIEW = 'kkapps.preview'


@dataclass
class Pending:
    owner: object
    run_id: str
    future: asyncio.Future


class PreviewBroker:
    def __init__(self, catalog):
        self.catalog = catalog
        self.pending = {}
        self.clients = {}

    def attach(self, run_id, owner, send):
        self.clients.setdefault(run_id, {})[owner] = send

    def detach(self, run_id, owner):
        clients = self.clients.get(run_id)
        if clients is not None:
            clients.pop(owner, None)
            if not clients:
                self.clients.pop(run_id, None)
        for pending in self.pending.values():
            if pending.owner is owner and pending.run_id == run_id and not pending.future.done():
                pending.future.set_result({'error': '验收页面已断开，请返回对话后重试浏览器验收'})

    async def request(self, run_id, app_id, steps, viewport):
        try:
            application = await asyncio.to_thread(self.catalog.describe, app_id)
        except (ManifestError, OSError, RecursionError):
            return {'error': '应用不可用，请先确认应用已发布到 KKApps'}
        clients = self.clients.get(run_id)
        if not clients:
            return {'error': '请在 kkbot WebUI 中打开对话，再重试浏览器验收'}
        owner, send = next(iter(clients.items()))
        request_id = uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = Pending(owner, run_id, future)
        envelope = {'run_id': run_id, 'request_id': request_id}
        try:
            send({'type': 'app_preview_request', **envelope, 'app': application,
                  'steps': steps, 'viewport': viewport})
            try:
                result = await asyncio.wait_for(future, 90)
            except asyncio.TimeoutError:
                return {'error': '侧栏验收超时，请保持发起任务的 WebUI 页面打开', 'timed_out': True}
            return {**result, 'untrusted': True}
        finally:
            self.pending.pop(request_id, None)
            if future.cancelled():
                send({'type': 'app_preview_cancel', **envelope})

    def resolve(self, owner, run_id, request_id, result):
        if not isinstance(request_id, str) or not isinstance(result, dict):
            return
        pending = self.pending.get(request_id)
        if (pending is None or pending.owner is not owner or pending.run_id != run_id
                or pending.future.done()):
            return
        pending.future.set_result(result)

    def close(self):
        self.clients.clear()
        for pending in self.pending.values():
            pending.future.cancel()


class PreviewPlugin(BuiltinPlugin):
    name = 'kkapps-preview'
    requires = (APP_CATALOG,)
    provides = (PREVIEW,)

    def setup(self, ctx):
        broker = PreviewBroker(ctx.get(APP_CATALOG))
        ctx.provide(PREVIEW, broker)
        ctx.effect(broker.close)


Plugin = PreviewPlugin
