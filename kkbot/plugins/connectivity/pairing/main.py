"""One outstanding invitation per computer. Public keys identify phones."""
import asyncio
import base64
import hashlib
import json
import secrets
import time

import segno
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ...base import BuiltinPlugin
from ..devices import DEVICES

PAIRING = 'mobile.pairing'


class Pairing:
    def __init__(self, devices):
        self.devices = devices
        self.pending = None
        self.reset()

    def reset(self):
        if self.pending and not self.pending.done():
            self.pending.set_result(False)
        self.pending = self.offer = self.qr = self.token = None
        self.until = self.failures = 0

    def invite(self, host, port, pin):
        self.reset()
        self.until = time.time() + 120
        self.token = secrets.token_hex(24)
        payload = dict(v=1, host=host, port=port, pin=pin, token=self.token, expires=int(self.until))
        self.qr = segno.make(json.dumps(payload, separators=(',', ':'))).png_data_uri(scale=6)

    def decide(self, ticket, approved, stop):
        if not self.offer or self.offer['ticket'] != ticket or time.time() >= self.until:
            raise ValueError('配对请求已失效')
        if approved:
            self.devices.bind(self.offer['id'], self.offer['name'], stop)
        self.pending.set_result(approved)
        self.reset()

    async def authenticate(self, hello, challenge, send):
        key = hello['id']
        if not isinstance(key, str) or len(key) != 64 or key != bytes.fromhex(key).hex():
            raise ValueError
        token = hello.get('token', '')
        proof = f"kkbot/1|{challenge}|{key}|{token}".encode()
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            base64.b64decode(hello['signature'], validate=True), proof)
        if not token:
            return key if self.devices.grant(key) else None
        if self.pending or self.devices.grant(key) or time.time() >= self.until:
            return None
        if not secrets.compare_digest(token, self.token):
            self.failures += 1
            if self.failures >= 5:
                self.reset()
            return None
        name = hello.get('name')
        if name not in ('iPhone', 'Android'):
            raise ValueError
        code = str(int(hashlib.sha256(proof).hexdigest()[:8], 16) % 1000000).zfill(6)
        self.offer = dict(id=key, name=name, code=code, ticket=secrets.token_hex(16))
        self.qr = self.token = None
        pending = self.pending = asyncio.get_running_loop().create_future()
        try:
            send(dict(type='confirm', code=code))
            return key if await asyncio.wait_for(pending, self.until - time.time()) else None
        finally:
            if self.pending is pending:
                self.reset()


class PairingPlugin(BuiltinPlugin):
    name = 'mobile-pairing'
    requires = (DEVICES,)
    provides = (PAIRING,)

    def setup(self, ctx):
        service = Pairing(ctx.get(DEVICES))
        ctx.provide(PAIRING, service)
        ctx.effect(service.reset)


Plugin = PairingPlugin
