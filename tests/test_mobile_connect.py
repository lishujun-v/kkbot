import asyncio
import base64
import hashlib
import ipaddress
import json
import ssl
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from kkbot.plugins.connectivity.transport import TRANSPORT
from kkbot.plugins.connectivity.transport import main as lan
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize


class MobileTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.finish = asyncio.Event()

        async def agent(prompt, model, config, observe, **kwargs):
            self.calls.append((prompt, config.execution_mode))
            self.options = (model, config.task_mode, config.workdir)
            observe(dict(node='start', sequence=1, status='running'))
            observe(dict(type='model_delta', kind='content', content='hello'))
            if prompt == 'interactive':
                await config.ask_user(dict(type='text', question='项目名？', input_hint='photo_ocr'))
                self.result = await config.approval('pwd', config.workdir, 'check')
            await self.finish.wait()
            observe(dict(node='end', sequence=7, status='completed'))
            return dict(status='completed', final_answer='hello world')

        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        paths = initialize(AppPaths(Path(root.name) / '.kkbot'), legacy_data=Path(root.name) / 'missing')
        self.workspace = paths.workspace
        self.model_id = 'b' * 32
        profiles = dict(profiles=[dict(id=self.model_id, model='selected', provider_id='test provider',
                                      has_api_key=True, api_key='secret', base_url='private')])
        store = SimpleNamespace(load=lambda: dict(api_key='test', model='mock'),
                                profiles=lambda: profiles,
                                select=lambda key: dict(api_key='test', model='selected', id=key))
        runtime = []
        self.make_app = lambda: create_app(store=store,
                         model_factory=lambda settings: settings['model'], agent_run=agent, paths=paths,
                         inspection={'attach': lambda _, service, scope: runtime.append(service)})
        self.runtime = runtime
        self.client = TestClient(TestServer(self.make_app(), host='127.0.0.1'))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.service = runtime[0].get_service(TRANSPORT)
        self.assertIsNone(self.service.server)
        self.enterContext(patch.object(lan, 'LAN', (ipaddress.ip_network('127.0.0.0/8'),)))
        self.enterContext(patch.object(lan, 'addresses', return_value=['127.0.0.1']))
        await self.service.listen('127.0.0.1', 0)
        self.private = Ed25519PrivateKey.generate()
        self.key = self.private.public_key().public_bytes_raw().hex()

    async def manage(self, action, **fields):
        r = await self.client.post('/api/mobile/devices', json=dict(action=action, **fields),
                                   headers={'X-KKBot-Devices': '1'})
        self.assertEqual(r.status, 200, await r.text())
        return await r.json()

    async def read(self):
        return json.loads(await asyncio.wait_for(self.reader.readline(), 3))

    def send(self, **fields):
        self.writer.write(json.dumps(fields).encode() + b'\n')

    async def connect(self, token=''):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        self.reader, self.writer = await asyncio.open_connection('127.0.0.1', self.service.port, ssl=ctx)
        self.addCleanup(self.writer.close)
        der = self.writer.get_extra_info('ssl_object').getpeercert(binary_form=True)
        self.assertEqual(hashlib.sha256(der).hexdigest(), self.service.pin)
        challenge = (await self.read())['challenge']
        proof = f'kkbot/1|{challenge}|{self.key}|{token}'.encode()
        self.send(id=self.key, signature=base64.b64encode(self.private.sign(proof)).decode(),
                  token=token, name='iPhone')
        return await self.read()

    async def pair(self, stop=True):
        self.assertTrue((await self.manage('invite'))['qr'].startswith('data:image/png'))
        phone = await self.connect(self.service.pairing.token)
        offer = (await self.manage('status'))['offer']
        self.assertEqual(phone['code'], offer['code'])
        await self.manage('approve', ticket=offer['ticket'], stop=stop)
        self.assertEqual((await self.read())['type'], 'ready')

    async def event(self, kind):
        while True:
            event = await self.read()
            if event['type'] == kind:
                return event
            self.assertNotIn(event['type'], ('failed', 'error', 'response'))

    async def test_mobile_run_options_require_independent_grants(self):
        await self.pair()
        request = dict(type='catalog', id='c'*32, op='run_options')
        self.send(**request)
        self.assertTrue((await self.read())['error'])
        run = dict(type='run', message='a'*32, prompt='selected options', thread='new')
        self.send(**run, model_id=self.model_id, task_mode='research')
        self.assertEqual((await self.event('failed'))['message'], run['message'])
        await self.manage('set_run_options', id=self.key, enabled=True)
        self.assertTrue((await self.connect())['run_options'])
        self.send(**request)
        self.assertEqual((await self.read())['models'],
                         [dict(id=self.model_id, name='selected', provider='test provider')])
        for option in (dict(model_id='unknown'), dict(task_mode='auto'), dict(workspace=['Project']),
                       dict(execution_mode='auto')):
            self.send(**run, **option)
            await self.event('failed')

        (self.workspace / 'Project' / 'Notes').mkdir(parents=True)
        (self.workspace / 'outside').symlink_to(self.workspace.parent, target_is_directory=True)
        await self.manage('set_workspaces', id=self.key, enabled=True)
        self.assertTrue((await self.connect())['workspaces'])
        self.send(type='catalog', id='c'*32, op='workspaces')
        items = (await self.read())['items']
        self.assertIn('Project', [item['name'] for item in items])
        self.assertTrue(all(item['folder'] and item['name'] not in ('outside', 'sessions') for item in items))
        for path in (['..'], ['outside'], ['sessions'], ['/tmp'], ['Project', '..']):
            self.send(**run, workspace=path)
            self.assertEqual((await self.event('failed'))['message'], run['message'])
        self.send(**run, model_id=self.model_id, task_mode='research', workspace=['Project', 'Notes'])
        await self.event('accepted')
        await self.event('model_delta')
        self.assertEqual(self.options, ('selected', 'research', (self.workspace / 'Project' / 'Notes').resolve()))
        self.assertEqual(self.calls, [('selected options', 'safe')])
        self.finish.set()
        self.assertEqual((await self.read())['type'], 'response')
        await self.manage('set_run_options', id=self.key, enabled=False)
        self.assertFalse((await self.connect())['run_options'])
        self.send(**request)
        self.assertTrue((await self.read())['error'])

    async def test_auto_mode_has_its_own_grant_and_submission_identity(self):
        await self.pair()
        self.assertFalse((await self.connect())['auto_run'])
        run = dict(type='run', message='a'*32, prompt='auto task', thread='new')
        await self.manage('set_approval', id=self.key, enabled=True)
        await self.connect()
        self.send(**run, execution_mode='auto')
        self.assertEqual((await self.read())['type'], 'failed')
        self.assertEqual(self.calls, [])

        await self.manage('set_approval', id=self.key, enabled=False)
        await self.manage('set_auto_run', id=self.key, enabled=True)
        ready = await self.connect()
        self.assertTrue(ready['auto_run'])
        self.assertFalse(ready['approval'])
        self.send(**run, execution_mode='ask')
        self.assertEqual((await self.read())['type'], 'failed')
        self.send(**run, execution_mode='auto')
        await self.event('accepted')
        await self.event('model_delta')
        self.assertEqual(self.calls, [('auto task', 'auto')])
        self.finish.set()
        await self.event('response')

        self.send(**run, execution_mode='safe')
        self.assertEqual((await self.read())['type'], 'failed')
        self.send(**run, execution_mode='auto')
        await self.event('accepted')
        await self.event('response')
        self.assertEqual(self.calls, [('auto task', 'auto')])
        await self.manage('set_auto_run', id=self.key, enabled=False)
        self.assertFalse((await self.connect())['auto_run'])
        self.send(**(run | dict(message='b'*32)), execution_mode='auto')
        self.assertEqual((await self.read())['type'], 'failed')

    async def test_push_survives_mobile_disconnect(self):
        from unittest.mock import AsyncMock
        delivered = asyncio.Queue()

        async def send(token):
            await delivered.put(token)
            return 200

        self.service.push.provider = SimpleNamespace(environment='development', close=AsyncMock(), send=send)
        await self.pair()
        token = 'bc' * 32
        self.send(type='run', message='a'*32, prompt='task', push_token=token)
        await self.event('model_delta')
        self.writer.close()
        await self.writer.wait_closed()
        self.finish.set()
        self.assertEqual(await asyncio.wait_for(delivered.get(), 2), token)
        self.assertFalse(self.service.push.watches)
        self.assertEqual(self.calls, [('task', 'safe')])

    async def test_desktop_and_phone_resolve_once(self):
        await self.pair()
        mid = 'a'*32
        run = dict(type='run', message=mid, prompt='interactive', execution_mode='ask')
        self.send(**run)
        await self.event('failed')
        await self.manage('set_approval', id=self.key, enabled=True)
        self.assertTrue((await self.connect())['approval'])
        self.send(**run)
        rid = (await self.event('accepted'))['run']
        question = await self.event('user_question')
        self.assertEqual(question['input_hint'], 'photo_ocr')
        self.send(type='user_answer', message=mid, request_id=question['request_id'], answer=' ')
        await self.event('user_answer_error')
        ws = await self.client.ws_connect('/api/ws')
        self.addAsyncCleanup(ws.close)
        session = self.service.devices.grant(self.key)['session']
        await ws.send_json(dict(type='resume', session_id=session, run_id=rid))
        await ws.send_json(dict(type='user_answer', run_id=rid, request_id=question['request_id'], answer='A'))
        await self.event('user_question_resolved')
        req = await self.event('approval_request')
        self.assertEqual(req['command'], 'pwd')
        decision = dict(type='approval_decision', request_id=req['request_id'])
        self.send(**decision, message='b'*32, approved=True)
        await self.event('approval_error')
        self.send(**decision, message=mid, approved=True)
        await self.event('approval_resolved')
        await ws.send_json(dict(**decision, run_id=rid, approved=False))
        while (await ws.receive_json(timeout=3)).get('type') != 'approval_error':
            pass
        self.assertTrue(self.result)
        self.finish.set()
        await self.event('response')
        self.assertEqual(self.calls, [('interactive', 'ask')])

    async def test_approval_revocation_on_pending_request(self):
        await self.pair()
        await self.manage('set_approval', id=self.key, enabled=True)
        await self.connect()
        mid = 'b'*32
        self.send(type='run', message=mid, prompt='interactive', execution_mode='ask')
        question = await self.event('user_question')
        self.send(type='user_answer', message=mid, request_id=question['request_id'], answer='A')
        req = await self.event('approval_request')
        await self.manage('set_approval', id=self.key, enabled=False)
        self.assertFalse((await self.connect())['approval'])
        self.send(type='resume', message=mid)
        self.assertNotIn('command', await self.event('approval_request'))
        self.send(type='approval_decision', request_id=req['request_id'], message=mid, approved=True)
        await self.event('approval_error')
        self.send(type='cancel', message=mid)
        await self.event('cancelled')

    async def test_recovery_and_revoke(self):
        await self.pair()
        msg = dict(type='run', message='a'*32, prompt='hi')
        self.send(**msg, execution_mode='auto')
        self.assertEqual((await self.read())['type'], 'failed')
        self.send(**msg)
        run = (await self.read())['run']
        self.assertEqual((await self.read())['type'], 'started')
        delta = await self.read()
        self.assertEqual(delta['text'], 'hello')
        self.writer.close()
        self.finish.set()
        self.assertEqual((await self.connect())['type'], 'ready')
        self.send(type='resume', message='a'*32, after=delta['seq'])
        self.assertEqual((await self.read())['run'], run)
        self.assertEqual((await self.read())['text'], 'hello world')
        self.send(**msg)
        self.assertEqual((await self.read())['run'], run)
        while (await self.read())['type'] != 'response':
            pass
        self.send(**dict(msg, prompt='changed'))
        self.assertEqual((await self.read())['type'], 'failed')
        self.assertEqual(self.calls, [('hi', 'safe')])
        await self.manage('revoke', id=self.key)
        self.assertFalse(await asyncio.wait_for(self.reader.readline(), 2))
        self.assertEqual((await self.connect())['type'], 'denied')

    async def test_invites_and_stop(self):
        await self.manage('invite')
        old = self.service.pairing.token
        self.service.pairing.until = 0
        self.assertEqual((await self.connect(old))['type'], 'denied')
        await self.pair()
        self.send(type='run', message='b'*32, prompt='stop')
        while (await self.read())['type'] != 'model_delta':
            pass
        self.send(type='cancel', message='b'*32)
        self.assertEqual((await self.read())['type'], 'cancelled')
        await self.manage('disable')
        self.assertIsNone(self.service.server)

    async def test_single_use_and_restricted_grant(self):
        response = await self.client.post('/api/mobile/devices', json=dict(action='enable'))
        self.assertEqual(response.status, 403)
        await self.manage('invite')
        token = self.service.pairing.token
        await self.connect(token)
        offer = (await self.manage('status'))['offer']
        await self.manage('approve', ticket=offer['ticket'], stop=False)
        self.assertFalse((await self.read())['stop'])
        self.writer.close()
        self.assertEqual((await self.connect(token))['type'], 'denied')
        self.assertEqual((await self.connect())['type'], 'ready')
        self.send(type='run', message='c'*32, prompt='hello')
        while (await self.read())['type'] != 'model_delta':
            pass
        self.send(type='cancel', message='c'*32)
        self.assertEqual((await self.read())['type'], 'failed')
        self.finish.set()
        self.assertEqual((await self.read())['type'], 'response')

    async def test_restart_restores_relay_only_after_explicit_enable(self):
        async def restart():
            await self.client.close()
            self.client = TestClient(TestServer(self.make_app(), host='127.0.0.1'))
            self.addAsyncCleanup(self.client.close)
            await self.client.start_server()
            return await self.manage('status')

        self.service.devices.bind(self.key, 'phone', False)
        self.assertIsNone((await restart())['host'])  # Pairing alone is not opt-in.
        with patch.object(lan.usb, 'available', return_value=True), \
                patch.object(lan.usb, 'devices', return_value=[]), \
                patch.object(lan.Transport, 'register', autospec=True) as register:
            await self.manage('enable', host='usb')
            await self.manage('invite')
            register.reset_mock()
            state = await restart()
            self.assertEqual(state['host'], 'usb')
            self.assertEqual(state['ttl'], 0)
            register.assert_called_once_with(self.runtime[-1].get_service(TRANSPORT), self.key)
            await self.manage('disable')
            register.reset_mock()
            self.assertIsNone((await restart())['host'])
            register.assert_not_called()
            self.assertEqual(self.calls, [])

    async def test_missing_lan_does_not_prevent_relay_registration(self):
        await self.service.close()
        self.service.devices.bind(self.key, 'phone', False)
        self.service.devices.save_transport('192.168.20.1')
        with patch.object(self.service, 'register') as register:
            await self.service.restore()
            register.assert_called_once_with(self.key)
        self.assertIsNone(self.service.server)
        self.assertFalse((await self.manage('status'))['local_ready'])
        await self.manage('disable')

    async def test_usb_without_lan_listener(self):
        from kkbot.plugins.connectivity.transport import usb

        await self.manage('disable')
        with patch.object(usb, 'available', return_value=True), patch.object(usb, 'devices', return_value=[]):
            state = await self.manage('enable', host='usb')
            self.assertIsNone(self.service.server)
            self.assertEqual(state['host'], 'usb')
            self.assertTrue((await self.manage('invite'))['qr'])
            task = self.service.cable.task
            await self.manage('disable')
            self.assertTrue(task.done())
            self.assertFalse(self.service.enabled)

    async def test_usb_tls_roles_and_physical_device_filter(self):
        import socket
        from kkbot.plugins.connectivity.transport import usb

        if not hasattr(socket, 'AF_UNIX'):
            self.skipTest('requires Unix sockets')
        entries = [{'DeviceID':i, 'Properties':{'ConnectionType':t}}
                   for i,t in enumerate(['Network','USB'])]
        with patch.object(usb, '_request', return_value={'DeviceList':entries}):
            self.assertEqual(await usb.devices(), [1])
        context, pin = self.service.devices.identity()
        local, remote = socket.socketpair()
        remote.setblocking(False)
        loop = asyncio.get_running_loop()
        async def request(sock, kind, **args):
            self.assertEqual(kind, 'Connect')
            self.assertEqual(args, dict(DeviceID=1, PortNumber=socket.htons(49179)))
            return {'Number':0}

        # Give the USB transport an already connected Unix socket, as usbmuxd does.
        original = socket.socket
        def make_socket(*args, **kwargs):
            if args == (socket.AF_UNIX, socket.SOCK_STREAM):
                return local
            return original(*args, **kwargs)
        client_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client_ctx.check_hostname = False
        client_ctx.verify_mode = ssl.CERT_NONE
        with patch.object(usb, '_request', request), patch.object(socket, 'socket',make_socket):
            desktop, phone = await asyncio.gather(usb._connect(1,context),
                asyncio.open_connection(sock=remote, ssl=client_ctx, server_hostname='localhost'))
        reader, writer = phone
        self.addCleanup(writer.close)
        cert = writer.get_extra_info('ssl_object').getpeercert(binary_form=True)
        self.assertEqual(hashlib.sha256(cert).hexdigest(),pin)
        task = loop.create_task(self.service._session(*desktop))
        challenge = json.loads(await asyncio.wait_for(reader.readline(),3))
        self.assertEqual(challenge['type'],'challenge')
        writer.close()
        await asyncio.wait_for(task,3)

    async def test_usb_and_lan_share_grant(self):
        from kkbot.plugins.connectivity.transport import usb

        await self.pair()
        await self.manage('disable')
        with patch.object(usb, 'available', return_value=True), patch.object(usb, 'devices', return_value=[]):
            await self.service.listen('usb', fallback='127.0.0.1', port=0)
            self.service.port = self.service.server.sockets[0].getsockname()[1]
            ready = await self.connect()
            self.assertEqual(ready['routes'], dict(usb=True, lan='127.0.0.1', remote=None))
            await self.manage('disable')

    async def test_remote_switch_and_replay(self):
        import importlib.util
        import time
        from unittest.mock import PropertyMock
        from connect.server import create_app as signal_app
        from kkbot.plugins.connectivity.signaling.main import Signaling, seal, unseal
        if not importlib.util.find_spec('aiortc'):
            self.skipTest('install remote extra')
        from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

        token = 'a'*48
        relay = TestClient(TestServer(signal_app(token)))
        await relay.start_server()
        self.addAsyncCleanup(relay.close)
        signal = self.service.remote.signal
        signal.url = str(relay.make_url('/signal').with_scheme('ws'))
        signal.token = token
        self.assertFalse(signal.configured)
        self.enterContext(patch.object(Signaling, 'configured', new_callable=PropertyMock, return_value=True))
        await self.pair()
        routes = (await self.connect())['routes']
        secret = base64.b64decode(routes['remote']['secret'])
        msg = dict(type='run', message='a'*32, prompt='hi')
        self.send(**msg)
        run = (await self.read())['run']
        await self.read()
        delta = await self.read()
        self.writer.close()
        for _ in range(100):
            if signal.connected:
                break
            await asyncio.sleep(.02)
        self.assertTrue(signal.connected)
        ws = await relay.ws_connect('/signal')
        await ws.send_json(dict(role='phone', room=hashlib.sha256(secret).hexdigest()))
        self.assertEqual(await ws.receive_json(timeout=3), {'ice': []})
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.addAsyncCleanup(pc.close)
        channel = pc.createDataChannel('kkbot/1')
        incoming = asyncio.StreamReader()
        channel.on('message', incoming.feed_data)
        channel.on('close', incoming.feed_eof)
        await pc.setLocalDescription(await pc.createOffer())
        offer = dict(id='b'*32, time=int(time.time()), sdp=pc.localDescription.sdp)
        raw = seal(secret, 'offer', offer)
        await ws.send_str(raw)
        response = unseal(secret, 'answer', await ws.receive_str(timeout=8))
        self.assertEqual(response['id'], offer['id'])
        with self.assertRaises(ValueError):
            signal.offer(secret, raw)
        await ws.close()
        await pc.setRemoteDescription(RTCSessionDescription(type='answer', sdp=response['sdp']))
        self.reader = incoming

        def write(data):
            channel.send(json.dumps(data).encode()+b'\n')

        challenge = (await self.read())['challenge']
        proof = f'kkbot/1|{challenge}|{self.key}|'.encode()
        write(dict(id=self.key, signature=base64.b64encode(self.private.sign(proof)).decode()))
        self.assertEqual((await self.read())['type'], 'ready')
        self.finish.set()
        write(dict(type='resume', message=msg['message'], after=delta['seq']))
        self.assertEqual((await self.read())['run'], run)
        self.assertEqual((await self.read())['text'], 'hello world')
        write(msg)
        self.assertEqual((await self.read())['run'], run)
        while (await self.read())['type'] != 'response':
            pass
        self.assertEqual(self.calls, [('hi', 'safe')])
        await self.manage('revoke', id=self.key)
        self.assertFalse(await asyncio.wait_for(incoming.readline(), 3))
        self.assertFalse(signal.connected)
