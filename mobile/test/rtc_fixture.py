"""Run from repo root with PYTHONPATH=. and an isolated iOS simulator."""
import asyncio
import base64
import ipaddress
import json
import sys
from contextlib import nullcontext
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, PropertyMock

from aiohttp import web
from aiohttp.test_utils import TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from connect.server import create_app as relay
from desktop_fixture import agent
from kkbot.plugins.connectivity.signaling.main import Signaling
from kkbot.plugins.connectivity.transport import TRANSPORT
from kkbot.plugins.connectivity.transport import main as lan
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize


async def smoke(root, cloud):
    paths = initialize(AppPaths(root/'.kkbot'), legacy_data=root/'missing')
    services = []
    app = create_app(store=SimpleNamespace(load=lambda: dict(api_key='test', model='mock')),
                     model_factory=lambda _: None, agent_run=agent, paths=paths,
                     inspection={'attach': lambda _, service, scope: services.append(service)})
    async with TestServer(app):
        transport = services[0].get_service(TRANSPORT)
        await transport.listen('127.0.0.1', 0)
        context, pin = transport.devices.identity()
        signal = transport.remote.signal
        server = None
        if cloud:
            config = json.loads((Path.home()/'.kkbot/data/connectivity/remote.json').read_text())
            signal.url, signal.token = config['url'], config['token']
        else:
            signal.token = 't'*48
            server = web.AppRunner(relay(signal.token))
            await server.setup()
            await web.TCPSite(server, '127.0.0.1', 49284).start()
            await web.TCPSite(server, '127.0.0.1', 49285, ssl_context=context).start()
            signal.url = 'ws://127.0.0.1:49284/signal'
        private = Ed25519PrivateKey.generate()
        key = private.public_key().public_bytes_raw().hex()
        transport.devices.bind(key, 'iPhone', True)
        remote = transport.register(key)
        if not cloud:
            remote['url'] = 'wss://127.0.0.1:49285/signal'
        for _ in range(100):
            if signal.connected:
                break
            await asyncio.sleep(.1)
        assert signal.connected
        result = asyncio.get_running_loop().create_future()

        async def test(request):
            if request.method == 'POST':
                result.set_result(await request.text())
                return web.Response()
            webrtc = '--webrtc' in sys.argv
            routes = dict(remote=remote)
            if not webrtc:
                routes['lan'] = '127.0.0.1'
            return web.json_response(dict(host='127.0.0.1', port=1 if webrtc else transport.port, pin=pin,
                seed=base64.b64encode(private.private_bytes_raw()).decode(), routes=routes))

        fixture = web.Application()
        fixture.router.add_route('*', '/test', test)
        try:
            async with TestServer(fixture, port=49283):
                print('Ready', flush=True)
                status = await asyncio.wait_for(result, 100)
                print(status, flush=True)
                expected = 'WebRTC' if '--webrtc' in sys.argv else '加密中继'
                assert status == expected + ' 你好，手机'
        finally:
            await transport.close()
            if server:
                await server.cleanup()


if __name__ == '__main__':
    cloud = '--cloud' in sys.argv
    with tempfile.TemporaryDirectory() as tmp, patch.object(lan, 'addresses', return_value=['127.0.0.1']), \
         patch.object(lan, 'LAN', (ipaddress.ip_network('127.0.0.0/8'),)), \
         (nullcontext() if cloud else patch.object(Signaling, 'configured', new_callable=PropertyMock, return_value=True)):
        asyncio.run(smoke(Path(tmp), cloud))
