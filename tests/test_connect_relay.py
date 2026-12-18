import asyncio
import base64
import hmac
import time
import unittest

from aiohttp.test_utils import TestClient, TestServer
from cryptography.exceptions import InvalidTag

from connect.server import create_app
from kkbot.plugins.connectivity.signaling.main import Signaling, seal


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.token = 'x'*48
        self.secret = 't'*48
        self.room = '1'*64
        self.client = TestClient(TestServer(create_app(self.token, 'turn.example.org', self.secret)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def connect(self, role, **fields):
        ws = await self.client.ws_connect('/signal')
        await ws.send_json(dict(role=role, room=self.room, **fields))
        return ws

    async def test_credentials_and_isolation(self):
        wrong = await self.connect('desktop', token='wrong')
        await wrong.receive(timeout=1)
        self.assertTrue(wrong.closed)
        desktop = await self.connect('desktop', token=self.token)
        self.assertEqual(await desktop.receive_json(timeout=1), {'ice': []})
        phone = await self.connect('phone')
        ice = (await phone.receive_json(timeout=1))['ice']
        self.assertEqual(len(ice), 3)
        user = ice[1]['username']
        self.assertTrue(time.time() < int(user.split(':')[0]) <= time.time()+3600)
        self.assertEqual(base64.b64decode(ice[1]['credential']), hmac.digest(self.secret.encode(), user.encode(), 'sha1'))
        duplicate = await self.connect('phone')
        await duplicate.receive(timeout=1)
        self.assertTrue(duplicate.closed)
        await phone.send_str('a'*84)
        packet = await desktop.receive_json(timeout=1)
        self.assertEqual(packet['offer'], 'a'*84)
        self.assertNotEqual(ice[1]['username'], packet['ice'][1]['username'])
        await desktop.close()
        await asyncio.wait_for(phone.receive(), 2)
        self.assertTrue(phone.closed)

    def test_authenticated_signals_only(self):
        signal = Signaling('wss://connect.example.org/signal', self.token)
        self.assertTrue(signal.configured)
        for url in ['http://localhost', 'ws://localhost', 'wss://[', 'wss://u:p@host']:
            self.assertFalse(Signaling(url, self.token).configured)
        key = b'x'*32
        data = dict(id='a'*32, time=int(time.time()), sdp='sample')
        with self.assertRaises(InvalidTag):
            signal.offer(key, seal(key, 'answer', data))
        with self.assertRaises(InvalidTag):
            signal.offer(key, seal(b'y'*32, 'offer', data))
        with self.assertRaises(ValueError):
            signal.offer(key, seal(key, 'offer', dict(data, time=1)))

    async def test_tls_channel_separate_and_coupled(self):
        desktop = await self.connect('desktop', token=self.token, mode='tls')
        self.assertEqual(await desktop.receive_json(timeout=2), {'tls': 1})
        wrong = await self.connect('phone')
        await wrong.receive(timeout=2)
        self.assertTrue(wrong.closed)
        phone = await self.connect('phone', mode='tls')
        self.assertEqual(await phone.receive_json(timeout=2), {'tls': 1})
        self.assertEqual(await desktop.receive_json(timeout=2), {'start': 1})
        await phone.send_bytes(b'a'*16384)
        self.assertEqual(await desktop.receive_bytes(timeout=2), b'a'*16384)
        await desktop.send_bytes(b'b')
        self.assertEqual(await phone.receive_bytes(timeout=2), b'b')
        await phone.close()
        await desktop.receive(timeout=2)
        self.assertTrue(desktop.closed)
