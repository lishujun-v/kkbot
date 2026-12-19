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
from ...observability.logging import get_logger
from .tunnel import tunnel

logger = get_logger(__name__)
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
        self.relays = set()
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
        active = self.relays if tls else self.connected
        mode = 'tls' if tls else 'rtc'
        # Bound the HTTP upgrade, never the lifetime of an established relay.
        timeout = aiohttp.ClientTimeout(total=12, connect=8)
        async with aiohttp.ClientSession(trust_env=False, timeout=timeout) as client:
            while True:
                try:
                    async with client.ws_connect(self.url, heartbeat=15, max_msg_size=49152) as ws:
                        # Never send a deployment credential across a redirect.
                        if ws._response.url != aiohttp.client_reqrep.URL(self.url):
                            raise ValueError
                        await ws.send_json(dict(role='desktop', room=room, token=self.token,
                                                mode=mode))
                        hello = await ws.receive_json(timeout=8)
                        if tls:
                            if hello != {'tls': 1}:
                                raise ValueError
                            active.add(room)
                            delay = 1
                            if await ws.receive_json() == {'start': 1}:
                                await tunnel(ws, *tls)
                                continue
                            raise ValueError
                        if not isinstance(hello, dict) or not isinstance(hello.get('ice'), list):
                            raise ValueError
                        active.add(room)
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
                except Exception as exc:
                    # This is the long-lived per-device retry boundary. Never log
                    # credentials, frame contents or URLs. Cancellation propagates.
                    logger.warning('Mobile {} disconnected ({}), retry in {}s',
                                   mode, type(exc).__name__, delay)
                finally:
                    active.discard(room)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 15)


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
