"""Desktop-only APNs provider. Never log the URL, bearer or signing key."""
import asyncio
import base64
import json
import os
import re
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

HOSTS = {'development': 'api.sandbox.push.apple.com', 'production': 'api.push.apple.com'}
PAYLOAD = json.dumps({'aps': {'alert': {'title': 'KKBot', 'body': '任务有更新，打开应用查看'},
                              'sound': 'default'}}).encode()


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode()


class Provider:
    def __init__(self, root):
        import httpcore
        config = json.loads((root / 'apns.json').read_text('utf8'))
        self.environment = config['environment']
        self.host = HOSTS[self.environment]
        self.team, self.kid = config['team_id'], config['key_id']
        if not all(re.fullmatch('[A-Z0-9]{10}', s) for s in (self.team, self.kid)):
            raise ValueError
        path = root / 'AuthKey.p8'
        if path.is_symlink() or (os.name == 'posix' and path.stat().st_mode & 0o077):
            raise ValueError
        self.key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(self.key, ec.EllipticCurvePrivateKey) or not isinstance(self.key.curve, ec.SECP256R1):
            raise ValueError
        self.pool = httpcore.AsyncConnectionPool(http1=False, http2=True, max_connections=2)
        self.issued = 0

    def bearer(self):
        now = int(time.time())
        if not 0 <= now - self.issued < 2700 or not self.issued:
            head = encode(json.dumps(dict(alg='ES256', kid=self.kid)).encode())
            claims = encode(json.dumps(dict(iss=self.team, iat=now)).encode())
            body = f'{head}.{claims}'
            der = self.key.sign(body.encode(), ec.ECDSA(hashes.SHA256()))
            signature = b''.join(n.to_bytes(32, 'big') for n in utils.decode_dss_signature(der))
            self.jwt = body + '.' + encode(signature)
            self.issued = now
        return self.jwt

    async def send(self, token):
        headers = {'authorization': 'bearer ' + self.bearer(), 'apns-topic': 'dev.kkbot.kkbotMobile',
                   'apns-push-type': 'alert', 'apns-priority': '10', 'apns-expiration': '0',
                   'apns-collapse-id': 'kkbot.task', 'content-type': 'application/json'}
        response = await asyncio.wait_for(self.pool.request(
            'POST', f'https://{self.host}/3/device/{token}', headers=headers, content=PAYLOAD), 8)
        return response.status

    async def close(self):
        await self.pool.aclose()
