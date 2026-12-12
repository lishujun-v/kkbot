"""Versioned HTTP and WebSocket transports for the public Agent SDK."""
import asyncio
import hmac
import json
import os
from pathlib import Path
from uuid import uuid4

from aiohttp import WSMsgType, web

from ...observability.logging import get_logger
from ...base import Plugin
from ..sdk import CAPABILITIES, SDK, validate_request

SERVER = 'agent.server'
log = get_logger(__name__)
MAX_REQUEST = 256 * 1024


class AgentServerPlugin(Plugin):
    name = 'agent-server'
    requires = (SDK,)
    provides = (SERVER,)
    config_schema = {
        'type': 'object', 'additionalProperties': False,
        'properties': {
            'capabilities': {'type': 'array', 'items': {'enum': list(CAPABILITIES)}, 'uniqueItems': True},
            'workspace': {'type': 'string', 'minLength': 1},
        },
    }

    def setup(self, ctx):
        sdk = ctx.get(SDK)
        ctx.provide(SERVER, lambda: create_app(sdk, self.config, os.environ.get('KKBOT_AGENT_TOKEN')))


def create_app(sdk, config, token):
    if not token or not token.isascii() or any(ch.isspace() for ch in token):
        raise ValueError('Set KKBOT_AGENT_TOKEN to a non-empty ASCII bearer token')
    allowed = set(config.get('capabilities', ()))
    workspace = config.get('workspace')
    if allowed and (not workspace or not Path(workspace).is_absolute() or not Path(workspace).is_dir()):
        raise ValueError('Server file capabilities require an absolute workspace directory')
    sockets = set()
    active = 0

    @web.middleware
    async def access(request, handler):
        nonlocal active
        authorization = request.headers.get('Authorization', '').encode()
        if not hmac.compare_digest(authorization, ('Bearer ' + token).encode()):
            raise web.HTTPUnauthorized(headers={'WWW-Authenticate': 'Bearer'})
        if active >= 8:
            raise web.HTTPTooManyRequests()
        active += 1
        try:
            return await handler(request)
        finally:
            active -= 1

    def validate(payload):
        validate_request(payload)
        if not allowed.issuperset(payload.get('capabilities', ())):
            raise PermissionError('Capability exceeds server policy')

    async def post(request):
        try:
            payload = await request.json()
            validate(payload)
            result = await sdk.run(payload, workspace=workspace)
        except PermissionError as exc:
            return web.json_response({'error': str(exc)}, status=403)
        except (ValueError, RecursionError) as exc:
            return web.json_response({'error': str(exc)}, status=400)
        return web.json_response(result)

    async def socket(request):
        ws = web.WebSocketResponse(max_msg_size=MAX_REQUEST, heartbeat=30)
        await ws.prepare(request)
        sockets.add(ws)
        pending = {}
        events = asyncio.Queue(maxsize=256)

        async def interact(kind, details):
            request_id = uuid4().hex
            answer = asyncio.get_running_loop().create_future()
            pending[request_id] = answer
            try:
                await events.put({'type': kind, 'id': request_id, **details})
                return await answer
            finally:
                pending.pop(request_id, None)

        async def run(payload):
            try:
                validate(payload)
                result = await sdk.run(payload, workspace=workspace,
                                       observe=events.put_nowait,
                                       approve=lambda name, args: interact('approval', {'tool': name, 'arguments': args}),
                                       ask=lambda question: interact('question', {'question': question}))
                await events.put({'type': 'result', **result})
            except (ValueError, PermissionError) as exc:
                await events.put({'type': 'error', 'message': str(exc)})
            except Exception:
                log.exception('External Agent run failed')
                await events.put({'type': 'error', 'message': 'Agent run failed'})

        async def send():
            while True:
                event = await events.get()
                await ws.send_json(event)
                if event['type'] in ('result', 'error'):
                    return

        async def receive():
            async for frame in ws:
                if frame.type != WSMsgType.TEXT:
                    break
                msg = frame.json()
                if isinstance(msg, dict) and msg.get('type') == 'cancel':
                    return
                if not isinstance(msg, dict) or not isinstance(msg.get('id'), str):
                    raise ValueError('Expected reply with interaction id')
                future = pending.get(msg['id'])
                if msg.get('type') != 'reply' or not future or future.done() or 'value' not in msg:
                    raise ValueError('Invalid interaction reply')
                future.set_result(msg['value'])

        tasks = []
        try:
            payload = await asyncio.wait_for(ws.receive_json(), 15)
            worker = asyncio.create_task(run(payload))
            reader = asyncio.create_task(receive())
            writer = asyncio.create_task(send())
            tasks.extend((worker, reader, writer))
            done, _ = await asyncio.wait((reader, writer), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if reader in done and writer not in done and not ws.closed:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
                await ws.send_json({'type': 'result', 'status': 'cancelled'})
        except (ValueError, TypeError, RecursionError, asyncio.TimeoutError):
            if not ws.closed:
                await ws.close(code=1007, message=b'Invalid Agent message')
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            sockets.discard(ws)
            await ws.close()
        return ws

    app = web.Application(client_max_size=MAX_REQUEST, middlewares=[access])
    async def shutdown(_app):
        await asyncio.gather(*(ws.close(code=1001) for ws in tuple(sockets)))

    app.on_shutdown.append(shutdown)
    app.router.add_post('/v1/runs', post)
    app.router.add_get('/v1/runs/ws', socket)
    return app
