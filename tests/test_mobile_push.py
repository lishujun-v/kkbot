import asyncio
import base64
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from kkbot.plugins.connectivity.push.apns import Provider
from kkbot.plugins.connectivity.push.main import Push


class PushTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.provider = SimpleNamespace(send=AsyncMock(return_value=200), close=AsyncMock())
        self.push = Push(SimpleNamespace(grant=lambda key: key == 'phone'), self.provider)
        self.addAsyncCleanup(self.push.close)
        self.token = 'ab' * 32
        self.push.watch('run', 'phone', self.token)

    async def test_cancel_obsolete_and_revoked(self):
        self.push.receive(dict(run_id='run', type='approval_request', request_id='a'))
        self.push.receive(dict(run_id='run', type='approval_resolved', request_id='a'))
        await asyncio.sleep(0.5)
        self.provider.send.assert_not_called()
        self.push.receive(dict(run_id='run', type='response'))
        self.push.clear('phone')
        await asyncio.sleep(0)
        self.provider.send.assert_not_called()

    async def test_question_then_terminal(self):
        for _ in range(2):
            self.push.receive(dict(run_id='run', type='user_question', request_id='r'))
        await asyncio.sleep(0.5)
        self.provider.send.assert_awaited_once_with(self.token)
        self.push.receive(dict(run_id='run', type='response'))
        await asyncio.sleep(0)
        self.assertEqual(self.provider.send.await_count, 2)

    async def test_only_watched_and_authorized(self):
        self.push.watch('gone', 'removed', self.token)
        self.push.watch('bad', 'phone', '../bad')
        for run in ('gone', 'bad', 'foreign', 'run', 'run'):
            self.push.receive(dict(run_id=run, type='error'))
        await asyncio.sleep(0)
        self.provider.send.assert_awaited_once_with(self.token)
        self.assertFalse(self.push.watches)

    @unittest.skipUnless(importlib.util.find_spec('httpcore') and importlib.util.find_spec('h2'), 'remote extra')
    async def test_signed_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = ec.generate_private_key(ec.SECP256R1())
            path = root / 'AuthKey.p8'
            path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            path.chmod(0o600)
            (root / 'apns.json').write_text(json.dumps(dict(team_id='A'*10, key_id='B'*10,
                                                         environment='development')))
            provider = Provider(root)
            self.addAsyncCleanup(provider.close)
            provider.pool.request = AsyncMock(return_value=SimpleNamespace(status=200))
            self.assertEqual(await provider.send(self.token), 200)
            args, kwargs = provider.pool.request.call_args
            self.assertEqual(args, ('POST', 'https://api.sandbox.push.apple.com/3/device/' + self.token))
            self.assertEqual(set(json.loads(kwargs['content'])), {'aps'})
            self.assertNotIn(self.token.encode(), kwargs['content'])
            jwt = kwargs['headers']['authorization'].split()[1]
            self.assertEqual(provider.bearer(), jwt)
            unsigned, signature = jwt.rsplit('.', 1)
            raw = base64.urlsafe_b64decode(signature + '==')
            der = utils.encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big'))
            key.public_key().verify(der, unsigned.encode(), ec.ECDSA(hashes.SHA256()))
