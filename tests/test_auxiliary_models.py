import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore


class AuxiliaryModelTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_edit_test_and_delete_separate_from_chat_models(self):
        requests = []

        async def classify(request):
            requests.append((request.headers.get('Authorization'), await request.json()))
            return web.json_response({'label': '排障', 'score': 0.92})

        service = web.Application()
        service.router.add_post('/classify', classify)
        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / 'kkbot'))
            store = SettingsStore(paths.settings)
            app = create_app(store=store, model_factory=None, agent_run=run_agent, paths=paths)
            async with TestClient(TestServer(app)) as client, TestServer(service) as upstream:
                route = '/api/auxiliary-models'
                profile = {'name': 'Decision', 'endpoint': str(upstream.make_url('/classify')),
                           'protocol': 'http-json', 'auth': 'bearer', 'token': 'demo-token',
                           'input': {'text': '依赖安装失败'},
                           'output_schema': {'type': 'object', 'required': ['label', 'score'],
                                             'properties': {'score': {'type': 'number'}}}}
                response = await client.post(route, json=profile)
                self.assertEqual(response.status, 200)
                saved = (await response.json())['service']
                self.assertTrue(saved['has_token'])
                self.assertNotIn('token', saved)
                self.assertEqual((paths.data / 'auxiliary-models.json').stat().st_mode & 0o777, 0o600)
                profiles = await client.get('/api/profiles')
                self.assertEqual((await profiles.json())['profiles'], [])
                edited = {**profile, 'id': saved['id'], 'token': '', 'name': 'Decision v2'}
                response = await client.post(route, json=edited)
                self.assertEqual(response.status, 200)
                response = await client.post(route + '/test', json=edited)
                self.assertEqual(response.status, 200)
                self.assertEqual(requests, [('Bearer demo-token', profile['input'])])
                mismatch = {**edited, 'output_schema': {'required': ['missing']}}
                response = await client.post(route + '/test', json=mismatch)
                self.assertEqual(response.status, 400)
                self.assertIn('响应不符合输出约定', (await response.json())['error'])
                new_origin = {**edited, 'endpoint': 'https://example.invalid/classify'}
                response = await client.post(route + '/test', json=new_origin)
                self.assertEqual(response.status, 400)
                self.assertEqual(len(requests), 2)
                response = await client.get(route)
                self.assertEqual([entry['name'] for entry in (await response.json())['services']], ['Decision v2'])
                response = await client.delete(route + '/' + saved['id'])
                self.assertEqual(response.status, 200)
                response = await client.get(route)
                self.assertEqual((await response.json())['services'], [])
