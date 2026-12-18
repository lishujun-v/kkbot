"""Ephemeral rendezvous only. The relay never receives the SDP encryption key."""
import asyncio
import base64
import hashlib
import hmac
import os
import re
import secrets
import time

from aiohttp import web


def create_app(token, turn_host='', turn_secret=''):
    if len(token) < 32 or not token.isascii():
        raise ValueError('Set a random CONNECT_TOKEN of at least 32 ASCII characters')
    if turn_host and (len(turn_secret) < 32 or not re.fullmatch('[a-zA-Z0-9.-]+', turn_host)):
        raise ValueError('Invalid TURN configuration')
    rooms = {}
    clients = set()

    def ice():
        if not turn_host:
            return []
        user = f'{int(time.time()) + 3600}:{secrets.token_hex(8)}'
        password = base64.b64encode(hmac.digest(turn_secret.encode(), user.encode(), 'sha1')).decode()
        return [dict(urls=f'stun:{turn_host}:3478'),
                dict(urls=f'turn:{turn_host}:3478?transport=udp', username=user, credential=password),
                dict(urls=f'turn:{turn_host}:3478?transport=tcp', username=user, credential=password)]

    async def signal(request):
        if len(clients) >= 256 or 'Origin' in request.headers:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=49152, compress=False)
        await ws.prepare(request)
        clients.add(ws)
        slot = room = None
        try:
            hello = await ws.receive_json(timeout=6)
            room = hello['room']
            if not re.fullmatch('[0-9a-f]{64}', room):
                return ws
            stream = hello.get('mode') == 'tls'
            room = (room, stream)
            if hello['role'] == 'desktop':
                if not secrets.compare_digest(hello['token'], token) or room in rooms:
                    return ws
                slot = rooms[room] = {'desktop': ws}
                other = 'phone'
            elif hello['role'] == 'phone' and room in rooms and 'phone' not in rooms[room]:
                slot = rooms[room]
                slot['phone'] = ws
                other = 'desktop'
            else:
                return ws
            if stream:
                await ws.send_json({'tls': 1})
                if other == 'desktop':
                    await slot['desktop'].send_json({'start': 1})
                allowance = 2097152
                stamp = time.monotonic()
                async for msg in ws:
                    now = time.monotonic()
                    allowance = min(2097152, allowance + (now - stamp)*256000)
                    stamp = now
                    if msg.type != web.WSMsgType.BINARY or not msg.data or len(msg.data) > allowance:
                        break
                    allowance -= len(msg.data)
                    remote = slot.get(other)
                    if not remote or remote.closed:
                        break
                    await remote.send_bytes(msg.data)
                return ws
            await ws.send_json({'ice': ice() if other == 'desktop' else []})
            last = -float('inf')
            async for msg in ws:
                if (msg.type != web.WSMsgType.TEXT or not re.fullmatch('[a-zA-Z0-9+/=]{40,48000}', msg.data)
                        or time.monotonic() - last < 1):
                    break
                last = time.monotonic()
                remote = slot.get(other)
                if remote and not remote.closed:
                    if other == 'desktop':
                        # The desktop socket can outlive TURN credentials.
                        await remote.send_json(dict(offer=msg.data, ice=ice()))
                    else:
                        await remote.send_str(msg.data)
        except (ValueError, TypeError, KeyError, asyncio.TimeoutError, ConnectionError):
            pass
        finally:
            clients.discard(ws)
            if slot and slot.get('desktop') is ws:
                rooms.pop(room, None)
                if 'phone' in slot:
                    await slot['phone'].close()
            elif slot and slot.get('phone') is ws:
                slot.pop('phone')
                if stream:
                    await slot['desktop'].close()
            await ws.close()
        return ws

    async def shutdown(app):
        await asyncio.gather(*(ws.close() for ws in list(clients)))

    app = web.Application()
    app.router.add_get('/signal', signal)
    app.on_shutdown.append(shutdown)
    return app


if __name__ == '__main__':
    web.run_app(create_app(os.environ['CONNECT_TOKEN'], os.getenv('TURN_HOST', ''),
                           os.getenv('TURN_SECRET', '')), host=os.getenv('CONNECT_BIND', '127.0.0.1'), port=int(os.getenv('CONNECT_PORT', '18765')), access_log=None)
