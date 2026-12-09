from tests.model_helpers import configure_model
"""Exercise WebSocket chat through the real agent and an HTTP model adapter."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.model.providers import create_model
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore


class ChatEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def test_streaming_chunks_arrive_before_provider_finishes(self):
        release = asyncio.Event()

        async def completion(request):
            self.assertTrue((await request.json())['stream'])
            response = web.StreamResponse(headers={'Content-Type': 'text/event-stream'})
            await response.prepare(request)
            for delta in ({'reasoning_content': '思考'}, {'content': '你'}):
                await response.write(('data: ' + json.dumps({'choices': [{'index': 0, 'delta': delta}]}, ensure_ascii=False) + '\n\n').encode())
            await release.wait()
            await response.write(('data: ' + json.dumps({'choices': [{'index': 0, 'delta': {'content': '好'}, 'finish_reason': 'stop'}]}, ensure_ascii=False) + '\n\ndata: [DONE]\n\n').encode())
            await response.write_eof()
            return response

        provider_app = web.Application()
        provider_app.router.add_post('/v1/chat/completions', completion)
        provider = TestServer(provider_app, host='127.0.0.1')
        await provider.start_server()
        try:
            with tempfile.TemporaryDirectory() as directory:
                paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
                store = SettingsStore(paths.settings)
                configure_model(store, {'provider': 'openai', 'model': 'test', 'base_url': str(provider.make_url('/v1')), 'api_key': 'test'})
                client = TestClient(TestServer(create_app(store=store, model_factory=create_model,
                                                           agent_run=run_agent, paths=paths), host='127.0.0.1'))
                try:
                    await client.start_server()
                    ws = await client.ws_connect('/api/ws')
                    await ws.send_json({'type': 'run', 'run_id': 'stream', 'session_id': 'chat', 'prompt': 'hello'})
                    deltas = []
                    while len(deltas) < 2:
                        event = await asyncio.wait_for(ws.receive_json(), 3)
                        if event.get('type') == 'model_delta':
                            deltas.append((event['kind'], event['content']))
                    self.assertEqual(deltas, [('thinking', '思考'), ('content', '你')])
                    self.assertFalse(release.is_set())
                    release.set()
                    while True:
                        event = await asyncio.wait_for(ws.receive_json(), 3)
                        if event.get('type') in ('response', 'error'):
                            break
                    self.assertEqual(event.get('content'), '你好')
                    saved = await (await client.get('/api/sessions/chat')).json()
                    self.assertTrue(any(e.get('type') == 'model_delta' for e in saved['runs'][0]['events']))
                    await ws.close()
                finally:
                    release.set()
                    await client.close()
        finally:
            await provider.close()

    async def test_anthropic_gateway_over_websocket(self):
        requests = []

        async def completion(request):
            self.assertEqual(request.headers.get('Authorization'), 'Bearer test-key')
            requests.append(await request.json())
            if len(requests) == 1:
                content = [{'type': 'tool_use', 'id': 'call-a', 'name': 'bash',
                            'input': {'command': 'pwd'}}]
            else:
                content = [{'type': 'text', 'text': '完成'}]
            return web.json_response({'content': content})

        provider_app = web.Application()
        provider_app.router.add_post('/gateway/v1/messages', completion)
        provider = TestServer(provider_app, host='127.0.0.1')
        await provider.start_server()
        try:
            with tempfile.TemporaryDirectory() as directory:
                paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
                store = SettingsStore(paths.settings)
                configure_model(store, {'provider': 'anthropic', 'model': 'test-model',
                            'base_url': str(provider.make_url('/gateway')), 'api_key': 'test-key'})
                client = TestClient(TestServer(create_app(store=store, model_factory=create_model,
                                                           agent_run=run_agent, paths=paths), host='127.0.0.1'))
                try:
                    await client.start_server()
                    ws = await client.ws_connect('/api/ws')
                    await ws.send_json({'type': 'run', 'run_id': 'anthropic', 'session_id': 'chat', 'prompt': '工作路径？'})
                    events = []
                    while True:
                        event = await asyncio.wait_for(ws.receive_json(), 10)
                        events.append(event)
                        if event.get('type') in ('response', 'error', 'cancelled'):
                            break
                    self.assertEqual(events[-1]['type'], 'response', events[-1])
                    self.assertEqual(events[-1]['content'], '完成')
                    self.assertTrue(any(e.get('type') == 'tool_result' and e['content']['exit_code'] == 0 for e in events))
                    self.assertEqual(requests[1]['messages'][-1]['content'][0]['type'], 'tool_result')
                    await ws.close()
                finally:
                    await client.close()
        finally:
            await provider.close()

    async def test_real_websocket_model_tool_and_session_history(self):
        requests = []

        async def completion(request):
            self.assertEqual(request.headers.get('Authorization'), 'Bearer test-key')
            body = await request.json()
            requests.append(body)
            if len(requests) == 1:
                message = {'role': 'assistant', 'content': None, 'tool_calls': [
                    {'id': 'call-1', 'type': 'function',
                     'function': {'name': 'bash', 'arguments': '{"command":"pwd"}'}}]}
            else:
                message = {'role': 'assistant', 'content': 'answer ' + str(len(requests))}
            return web.json_response({'choices': [{'message': message}]})

        provider_app = web.Application()
        provider_app.router.add_post('/v1/chat/completions', completion)
        provider = TestServer(provider_app, host='127.0.0.1')
        await provider.start_server()
        try:
            with tempfile.TemporaryDirectory() as directory:
                paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
                store = SettingsStore(paths.settings)
                configure_model(store, {'provider': 'openai', 'model': 'test-model',
                            'base_url': str(provider.make_url('/v1')), 'api_key': 'test-key'})
                app = create_app(store=store, model_factory=create_model, agent_run=run_agent, paths=paths)
                client = TestClient(TestServer(app, host='127.0.0.1'))
                try:
                    await client.start_server()
                    self.assertEqual((await client.get('/')).status, 200)
                    self.assertEqual((await client.get('/transport.js')).status, 200)
                    ws = await client.ws_connect('/api/ws')
                    all_events = []
                    for run_id, prompt in [('first', 'first question'), ('second', 'follow-up')]:
                        await ws.send_json({'type': 'run', 'run_id': run_id, 'session_id': 'chat-one',
                                            'prompt': prompt, 'history': [], 'workdir': str(paths.workspace)})
                        events = []
                        while True:
                            event = await asyncio.wait_for(ws.receive_json(), 10)
                            events.append(event)
                            if event.get('type') in ('response', 'error', 'cancelled'):
                                break
                        self.assertEqual(events[-1]['type'], 'response', events[-1])
                        all_events.append(events)
                    self.assertTrue(any(e.get('type') == 'tool_result' and e['content']['exit_code'] == 0
                                        for e in all_events[0]))
                    follow_up = requests[2]['messages']
                    self.assertIn({'role': 'user', 'content': 'first question'}, follow_up[:-2])
                    self.assertTrue(any(message['role'] == 'tool' and message['tool_call_id'] == 'call-1'
                                        for message in follow_up[:-2]))
                    self.assertEqual(follow_up[-2:], [
                        {'role': 'assistant', 'content': 'answer 2'},
                        {'role': 'user', 'content': 'follow-up'}])
                    response = await client.get('/api/sessions/chat-one')
                    session = await response.json()
                    self.assertEqual([run['status'] for run in session['runs']], ['completed', 'completed'])
                    await ws.close()
                finally:
                    await client.close()
        finally:
            await provider.close()
