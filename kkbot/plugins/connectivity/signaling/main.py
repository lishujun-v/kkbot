"""Authenticated, encrypted, single-use SDP exchange for paired devices."""
import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import aiohttp
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ...base import BuiltinPlugin
from .tunnel import tunnel

SIGNALING = 'mobile.signaling'


def seal(secret, kind, payload):
    nonce = secrets.token_bytes(12)
    cipher = AESGCM(secret).encrypt(nonce, json.dumps(payload).encode(), kind.encode())
    return base64.b64encode(nonce + cipher).decode()


def unseal(secret, kind, raw):
    blob = base64.b64decode(raw, validate=True)
    return json.loads(AESGCM(secret).decrypt(blob[:12], blob[12:], kind.encode()))


class Signaling:
    def __init__(self, url, token):
        self.url, self.token = url, token
        self.connected = set()
        self.used = {}

    @property
    def configured(self):
        try:
            parsed = urlsplit(self.url)
            if parsed.port == 0 or parsed.fragment or parsed.query:
                return False
        except ValueError:
            return False
        return bool(parsed.scheme == 'wss' and parsed.hostname and parsed.username is None
                    and len(self.token) >= 32 and self.token.isascii())

    def offer(self, secret, raw):
        data = unseal(secret, 'offer', raw)
        now = time.time()
        self.used = {k: t for k, t in self.used.items() if t > now}
        if (not re.fullmatch('[0-9a-f]{32}', data['id']) or data['id'] in self.used
                or abs(now - int(data['time'])) > 90 or not isinstance(data['sdp'], str)):
            raise ValueError
        self.used[data['id']] = now + 181
        return data

    async def listen(self, secret, answer, *, tls=None):
        if tls:
            secret = b'kkbot/tls/1/' + secret
        room = hashlib.sha256(secret).hexdigest()
        delay = 1
        async with aiohttp.ClientSession(trust_env=False) as client:
            while True:
                try:
                    async with client.ws_connect(self.url, heartbeat=25, max_msg_size=49152) as ws:
                        # Never send a deployment credential across a redirect.
                        if ws._response.url != aiohttp.client_reqrep.URL(self.url):
                            return
                        await ws.send_json(dict(role='desktop', room=room, token=self.token,
                                                mode='tls' if tls else 'rtc'))
                        hello = await ws.receive_json(timeout=8)
                        if tls:
                            if hello != {'tls': 1}:
                                raise ValueError
                            delay = 1
                            if await ws.receive_json() == {'start': 1}:
                                await tunnel(ws, *tls)
                            continue
                        self.connected.add(room)
                        delay = 1
                        async for msg in ws:
                            if msg.type != aiohttp.WSMsgType.TEXT:
                                break
                            try:
                                packet = msg.json()
                                ice = packet['ice']
                                offer = self.offer(secret, packet['offer'])
                                sdp = await asyncio.wait_for(answer(offer['sdp'], ice), 18)
                                await ws.send_str(seal(secret, 'answer', dict(id=offer['id'], sdp=sdp)))
                            except (InvalidTag, ValueError, TypeError, KeyError, RecursionError, asyncio.TimeoutError):
                                continue
                except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError, TypeError, KeyError):
                    pass
                finally:
                    self.connected.discard(room)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)


class SignalingPlugin(BuiltinPlugin):
    name = 'mobile-signaling'
    provides = (SIGNALING,)

    def __init__(self, config, *, data_dir):
        super().__init__(config)
        self.path = data_dir / 'connectivity' / 'remote.json'

    def setup(self, ctx):
        url, token = os.getenv('KKBOT_CONNECT_URL'), os.getenv('KKBOT_CONNECT_TOKEN')
        if url is None and token is None:
            try:
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                url, token = saved['url'], saved['token']
                if not isinstance(url, str) or not isinstance(token, str):
                    raise ValueError
            except FileNotFoundError:
                pass
            except (KeyError, OSError, TypeError, ValueError):
                url, token = 'invalid', ''
        ctx.provide(SIGNALING, Signaling(url or '', token or ''))


Plugin = SignalingPlugin
