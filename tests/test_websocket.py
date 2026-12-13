from tests.model_helpers import configure_model
from tests.server_helpers import running_app
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import WSMsgType
from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore


class ToolModel:
    def __init__(self):
        self.count = 0

    async def complete(self, messages, tools):
        self.count += 1
        if self.count == 1:
            return {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call-1', 'type': 'function', 'function': {'name': 'bash', 'arguments': '{"command":"pwd"}'}}]}
        return {'role': 'assistant', 'content': 'done'}


class FakeSocket:
    def __init__(self, **kwargs):
        self.events = []
        self.done = asyncio.Event()
        self.sent = False

    async def prepare(self, request):
        pass

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.sent:
            self.sent = True
            return SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps({'type': 'run', 'run_id': 'test', 'prompt': 'hello'}))
        await asyncio.wait_for(self.done.wait(), 3)
        raise StopAsyncIteration

    async def send_json(self, event):
        self.events.append(event)
        if event.get('type') == 'response':
            self.done.set()


class WebSocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_brand_logo_is_shared_and_can_be_overridden_at_startup(self):
        from aiohttp.test_utils import TestClient, TestServer
        from kkbot.plugins.loader import load_plugin_registry
        from kkbot.plugins.server.http import LOGO_URL

        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            server_plugin = next(plugin for plugin in load_plugin_registry(paths.plugins) if plugin.name == 'server')
            branding = paths.root / 'branding'
            branding.mkdir()
            custom = b'<svg xmlns="http://www.w3.org/2000/svg"><title>Custom mark</title></svg>'
            (branding / 'custom.svg').write_bytes(custom)

            for logo, mime in ((server_plugin.config['logo'], 'image/png'), ('custom.svg', 'image/svg+xml')):
                with self.subTest(logo=logo):
                    app = create_app(store=SettingsStore(paths.settings), model_factory=None,
                                     agent_run=None, paths=paths, logo=logo)
                    async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                        page = await (await client.get('/')).text()
                        self.assertIn(f'rel="icon" href="{LOGO_URL}"', page)
                        self.assertIn(f'class="rail-mark" src="{LOGO_URL}"', page)
                        response = await client.get(LOGO_URL)
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.content_type, mime)
                        self.assertEqual(response.headers['Cache-Control'], 'no-store')
                        body = await response.read()
                        if logo == 'custom.svg':
                            self.assertEqual(body, custom)
                        else:
                            self.assertTrue(body.startswith(b'\x89PNG\r\n\x1a\n'))

    async def test_file_reference_reaches_agent_and_survives_in_chat_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = initialize(AppPaths(root / '.kkbot'), legacy_data=root / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'openai', 'model': 'test',
                                    'base_url': 'https://example.com/v1', 'api_key': 'test'})
            reference = {'path': str(paths.workspace / 'guide.md'), 'text': '选中的文字',
                         'before': '上一段', 'after': '下一段', 'line_start': 3, 'line_end': 3}
            seen = []

            async def agent(prompt, model, config, **kwargs):
                seen.append((prompt, kwargs['history']))
                return {'status': 'completed', 'final_answer': '回答'}

            class Socket(FakeSocket):
                def __init__(self, payload):
                    super().__init__()
                    self.payload = payload

                async def __anext__(self):
                    if not self.sent:
                        self.sent = True
                        return SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(self.payload))
                    await asyncio.wait_for(self.done.wait(), 3)
                    raise StopAsyncIteration

                async def send_json(self, event):
                    await super().send_json(event)
                    if event['type'] == 'error':
                        self.done.set()

            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths)
            handler = next(r.handler for r in app.router.routes() if r.resource.canonical == '/api/ws')

            async def send(run_id, prompt, references):
                socket = Socket(dict(type='run', run_id=run_id, session_id='quoted', prompt=prompt,
                                     file_references=references))
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=socket):
                    await handler(object())
                return socket.events[-1]['type']

            async with running_app(app):
                self.assertEqual(await send('invalid', '这是什么意思？', [{**reference, 'text': 'x'*4001}]), 'error')
                self.assertEqual(await send('first', '这是什么意思？', [reference]), 'response')
                self.assertEqual(await send('second', '再解释一下', []), 'response')
                # Re-open SQLite to exercise the same data used after refresh or restart.
                from kkbot.plugins.session import SessionStore
                sessions = SessionStore(paths.workspace)
                try:
                    first, second = sessions.get('quoted')['runs']
                    self.assertEqual(first['prompt'], '这是什么意思？')
                    self.assertEqual(first['file_references'], [reference])
                    self.assertEqual(second['file_references'], [])
                finally:
                    sessions.close()
            self.assertIn(json.dumps([reference], ensure_ascii=False), seen[0][0])
            self.assertEqual(seen[1][1][0]['content'], seen[0][0])

    async def test_detached_run_replays_progress_and_keeps_waiting_for_input(self):
        class Socket:
            def __init__(self, *frames):
                self.incoming = asyncio.Queue()
                self.outgoing = asyncio.Queue()
                for frame in frames:
                    self.incoming.put_nowait(frame)

            async def prepare(self, request):
                pass

            async def __aiter__(self):
                while (frame := await self.incoming.get()) is not None:
                    yield SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(frame))

            async def send_json(self, event):
                self.outgoing.put_nowait(event)

            async def receive(self):
                return await asyncio.wait_for(self.outgoing.get(), 2)

        ask = asyncio.Event()
        waiting = asyncio.Event()
        finish = asyncio.Event()
        answer_received = asyncio.Event()
        executions = []

        async def agent(prompt, model, config, *, observe, **kwargs):
            executions.append(config.run_id)
            await ask.wait()
            observe({'type': 'model_delta', 'kind': 'content', 'content': 'offline progress'})
            waiting.set()
            answer = await config.ask_user({'question': 'Which one?', 'type': 'text'})
            answer_received.set()
            await finish.wait()
            return {'status': 'completed', 'final_answer': answer}

        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'test'})
            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths)
            handler = next(route.handler for route in app.router.routes() if route.resource.canonical == '/api/ws')
            detail = next(route.handler for route in app.router.routes()
                          if route.resource.canonical == '/api/sessions/{session_id}' and route.method == 'GET')
            request = SimpleNamespace(method='GET', match_info={'session_id': 'chat'})
            run = {'run_id': 'keep-running', 'session_id': 'chat'}
            async with running_app(app):
                first = Socket({'type': 'run', **run, 'prompt': 'start'})
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=first):
                    connection = asyncio.create_task(handler(None))
                    started = await first.receive()
                    self.assertEqual(started['type'], 'started')
                    first.incoming.put_nowait(None)
                    await connection
                ask.set()
                await asyncio.wait_for(waiting.wait(), 2)
                snapshot = json.loads((await detail(request)).text)['runs'][0]
                self.assertEqual(snapshot['status'], 'running')
                self.assertTrue(snapshot['live'])

                second = Socket({'type': 'resume', **run, 'after': started['event_seq']})
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=second):
                    connection = asyncio.create_task(handler(None))
                    self.assertEqual((await second.receive())['content'], 'offline progress')
                    question = await second.receive()
                    attached = await second.receive()
                    self.assertEqual((question['type'], attached['type']), ('user_question', 'attached'))
                    second.incoming.put_nowait({'type': 'user_answer', **run, 'request_id': question['request_id'],
                                                'answer': 'picked'})
                    await asyncio.wait_for(answer_received.wait(), 2)
                    resolved = await second.receive()
                    self.assertEqual(resolved['type'], 'user_question_resolved')
                    second.incoming.put_nowait(None)
                    await connection
                finish.set()
                async def completed():
                    while True:
                        snapshot = json.loads((await detail(request)).text)['runs'][0]
                        if snapshot['status'] == 'completed':
                            return snapshot
                        await asyncio.sleep(0.01)
                snapshot = await asyncio.wait_for(completed(), 2)
                self.assertNotIn('live', snapshot)
                third = Socket({'type': 'resume', **run, 'after': resolved['event_seq']})
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=third):
                    connection = asyncio.create_task(handler(None))
                    response = await third.receive()
                    third.incoming.put_nowait(None)
                    await connection
                self.assertEqual((response['type'], response['content']), ('response', 'picked'))
                self.assertEqual(executions, ['keep-running'])

    async def test_tool_events_reach_socket_before_response(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'openai', 'model': 'test', 'base_url': 'https://example.com/v1', 'api_key': 'secret'})
            app = create_app(store=store, model_factory=lambda _: ToolModel(), agent_run=run_agent, paths=paths)
            handler = next(route.handler for route in app.router.routes() if route.resource.canonical == '/api/ws' and route.method == 'GET')
            fake = FakeSocket()
            async with running_app(app):
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=fake):
                    await handler(object())
            events = fake.events
            self.assertTrue(all(e['run_id'] == 'test' for e in events))
            types = [e.get('type') for e in events]
            self.assertLess(types.index('tool_start'), types.index('tool_result'))
            self.assertLess(types.index('tool_result'), types.index('response'))
            trace = [json.loads(line) for line in (paths.workspace / 'sessions' / 'test.jsonl').read_text().splitlines()]
            self.assertTrue(any(e.get('type') == 'tool_start' for e in trace))
            self.assertTrue(any(e.get('type') == 'tool_result' for e in trace))
            self.assertEqual(trace[-1]['status'], 'completed')
            result = next(e for e in events if e.get('type') == 'tool_result')
            self.assertEqual(result['call_id'], 'call-1')
            self.assertEqual(result['content']['exit_code'], 0)
            self.assertEqual(Path(result['content']['stdout'].strip()).resolve(), paths.workspace.resolve())


class WebSocketIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_run_updates_model_effort_and_authorization_between_calls(self):
        from aiohttp.test_utils import TestClient, TestServer

        first_request = asyncio.Event()
        release_request = asyncio.Event()
        seen = []
        command = {'command': 'printf unexpected > should-not-run.txt', 'sandbox_permissions': 'full_access',
                   'justification': 'Verify the approval decision'}

        class Model:
            def __init__(self, settings):
                self.model = settings['model']
                self.budget = settings.get('thinking_token_budget')

            async def complete(self, messages, tools):
                seen.append((self.model, self.budget, messages))
                if self.model == 'original':
                    first_request.set()
                    await release_request.wait()
                    return {'role': 'assistant', 'tool_calls': [
                        {'id': 'command', 'type': 'function', 'function': {
                            'name': 'bash', 'arguments': json.dumps(command)}}]}
                return {'role': 'assistant', 'content': 'Continued with the new selection'}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = initialize(AppPaths(root / '.kkbot'), legacy_data=root / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'openai', 'model': 'original',
                                    'base_url': 'https://example.com/v1', 'api_key': 'test'})
            profile = store.save_profile({'provider_id': 'openai', 'model': 'next',
                                          'thinking_token_budget': 1000, 'max_tokens': 8192})['profiles'][-1]
            app = create_app(store=store, model_factory=Model, agent_run=run_agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as ws:
                    async def wait_for_event(kind):
                        while True:
                            event = await ws.receive_json(timeout=2)
                            self.assertNotEqual(event.get('type'), 'error', event)
                            if event.get('type') == kind:
                                return event

                    async def update(ident, **settings):
                        await ws.send_json({'type': 'update_run_settings', 'run_id': 'switch',
                                            'request_id': ident, 'settings': settings})

                    await ws.send_json({'type': 'run', 'run_id': 'switch', 'session_id': 'chat',
                                        'prompt': 'Process the task', 'execution_mode': 'safe', 'task_mode': 'code'})
                    await asyncio.wait_for(first_request.wait(), 2)
                    await update('invalid', model_id='unknown', execution_mode='auto')
                    self.assertEqual((await wait_for_event('run_settings_error'))['request_id'], 'invalid')
                    await update('model', model_id=profile['id'], reasoning_effort='high', execution_mode='ask')
                    changes = await wait_for_event('run_settings_changed')
                    self.assertEqual((changes['model_id'], changes['reasoning_effort'], changes['execution_mode']),
                                     (profile['id'], 'high', 'ask'))
                    self.assertEqual(len(seen), 1)
                    release_request.set()
                    request = await wait_for_event('approval_request')
                    await update('bad-mode', task_mode='invalid', execution_mode='auto')
                    self.assertEqual((await wait_for_event('run_settings_error'))['request_id'], 'bad-mode')
                    await update('safe', execution_mode='safe', task_mode='research')
                    await wait_for_event('run_settings_changed')
                    resolved = await wait_for_event('approval_resolved')
                    self.assertEqual(resolved['request_id'], request['request_id'])
                    self.assertFalse(resolved['approved'])
                    self.assertEqual((await wait_for_event('response'))['content'], 'Continued with the new selection')
                session = await (await client.get('/api/sessions/chat')).json()
                self.assertEqual(session['runs'][0]['task_mode'], 'research')
                self.assertEqual([event['request_id'] for event in session['runs'][0]['events']
                                  if event.get('type') == 'run_settings_changed'], ['model', 'safe'])
            self.assertFalse((paths.workspace / 'should-not-run.txt').exists())
            self.assertEqual(store.select(profile['id'])['thinking_token_budget'], 1000)

        self.assertEqual([(model, budget) for model, budget, _ in seen], [('original', 1000), ('next', 2000)])
        self.assertIn('当前 工具执行模式：安全', seen[-1][2][0]['content'])
        self.assertIn('本次任务使用代码模式', seen[0][2][0]['content'])
        self.assertIn('本次任务使用调研模式', seen[-1][2][0]['content'])
        self.assertNotIn('代码工作流索引', seen[-1][2][0]['content'])
        self.assertNotIn('本次任务使用代码模式', seen[-1][2][0]['content'])
        self.assertEqual(seen[-1][2][-1]['tool_call_id'], 'command')
        self.assertIn('未授权', seen[-1][2][-1]['content'])

    async def test_model_created_plan_reaches_socket_and_resumes_in_react(self):
        from aiohttp.test_utils import TestClient, TestServer

        calls = []
        step_waiting = asyncio.Event()
        steps = [{'id': 'verify', 'title': 'Verify', 'goal': 'Check result', 'depends_on': []}]

        class Model:
            async def complete(self, messages, tools):
                calls.append([tool['function']['name'] for tool in tools])
                if len(calls) == 1:
                    return {'role': 'assistant', 'tool_calls': [
                        {'id': 'plan', 'type': 'function', 'function': {
                            'name': 'create_plan', 'arguments': json.dumps({'steps': steps})}}]}
                if len(calls) == 2:
                    step_waiting.set()
                    await asyncio.Event().wait()
                if len(calls) == 3:
                    return {'role': 'assistant', 'content': '{"status":"completed","summary":"Verified"}'}
                return {'role': 'assistant', 'content': 'Done'}

        model = Model()
        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'test'})
            app = create_app(store=store, model_factory=lambda _: model, agent_run=run_agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as socket:
                    async def wait_for_event(kind):
                        while True:
                            event = await socket.receive_json(timeout=2)
                            self.assertNotEqual(event.get('type'), 'error', event)
                            if event.get('type') == kind:
                                return event

                    await socket.send_json({'type': 'run', 'run_id': 'original', 'session_id': 'auto-plan',
                                            'agent_mode': 'react', 'prompt': 'Verify my result'})
                    created = await wait_for_event('plan_created')
                    self.assertEqual((created['source'], created['steps']), ('agent', steps))
                    await asyncio.wait_for(step_waiting.wait(), 2)
                    await socket.send_json({'type': 'cancel', 'run_id': 'original'})
                    await wait_for_event('cancelled')
                    await socket.send_json({'type': 'run', 'run_id': 'continued', 'session_id': 'auto-plan',
                                            'agent_mode': 'react', 'prompt': '继续'})
                    status = await wait_for_event('plan_status')
                    self.assertEqual(status['status'], 'resuming')
                    self.assertEqual((await wait_for_event('response'))['content'], 'Done')

                session = await (await client.get('/api/sessions/auto-plan')).json()
                self.assertEqual([run['agent_mode'] for run in session['runs']], ['react', 'react'])
                self.assertEqual([run['status'] for run in session['runs']], ['cancelled', 'completed'])
        self.assertEqual(len(calls), 4)
        self.assertIn('create_plan', calls[0])
        self.assertTrue(all('create_plan' not in tools for tools in calls[1:]))

    async def test_reconnected_client_can_stop_the_same_run(self):
        from aiohttp.test_utils import TestClient, TestServer

        started = asyncio.Event()
        stopped = asyncio.Event()
        runs = []

        async def agent(prompt, model, config, **kwargs):
            runs.append(config.run_id)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'test'})
            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths)
            run = {'run_id': 'cancel-me', 'session_id': 'live-chat'}
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as first:
                    await first.send_json({'type': 'run', **run, 'prompt': 'wait'})
                    event = await first.receive_json(timeout=2)
                    self.assertEqual(event['type'], 'started')
                    await asyncio.wait_for(started.wait(), 2)
                async with client.ws_connect('/api/ws') as second:
                    self.assertFalse(stopped.is_set())
                    await second.send_json({'type': 'resume', **run, 'after': event['event_seq']})
                    self.assertEqual((await second.receive_json(timeout=2))['type'], 'attached')
                    await second.send_json({'type': 'cancel', 'run_id': run['run_id']})
                    result = await second.receive_json(timeout=2)
                    self.assertEqual(result['type'], 'cancelled')
                self.assertTrue(stopped.is_set())
                self.assertEqual(runs, [run['run_id']])
                session = await (await client.get('/api/sessions/live-chat')).json()
                self.assertEqual(session['runs'][0]['status'], 'cancelled')

    async def test_reasoning_effort_applies_per_run_and_is_recorded(self):
        from aiohttp.test_utils import TestClient, TestServer
        from kkbot.plugins.model import create_model

        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'openai', 'model': 'inkling', 'base_url': 'https://example.com', 'api_key': 'secret'})
            profile_id = store.profiles()['active_profile']
            store.save_profile({'id':profile_id, 'provider_id':'openai', 'model':'inkling',
                                'max_tokens':32768, 'thinking_token_budget':4096})
            seen = []

            async def agent(prompt, model, config, **kwargs):
                seen.append(model._body([], []))
                return {'status':'completed', 'final_answer':'ok'}

            app = create_app(store=store, model_factory=create_model, agent_run=agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                options = await (await client.get('/api/profiles')).json()
                self.assertEqual([level['tokens'] for level in options['reasoning_efforts']],
                                 [500, 1000, 2000, 3000, 4000])
                self.assertEqual(options['profiles'][0]['reasoning']['default'], 'medium')
                async with client.ws_connect('/api/ws') as ws:
                    for index, effort in enumerate(('high', 'low', 'medium', 'xhigh', 'ultra', None, 'invalid')):
                        await ws.send_json({'type':'run', 'run_id':f'effort-{index}', 'session_id':'test',
                                            'prompt':'hi', 'model_id':profile_id, 'reasoning_effort':effort})
                        event = await ws.receive_json(timeout=2)
                        if effort != 'invalid':
                            self.assertEqual(event['type'], 'started')
                            self.assertEqual(event.get('reasoning_effort'), effort or 'medium')
                            self.assertEqual((await ws.receive_json(timeout=2))['type'], 'response')
                        else:
                            self.assertEqual(event['type'], 'error')
                restored = await (await client.get('/api/sessions/test')).json()
                self.assertEqual(restored['runs'][0]['events'][0]['reasoning_effort'], 'high')
            self.assertEqual([body['thinking_token_budget'] for body in seen], [2000, 500, 1000, 3000, 4000, 1000])
            self.assertEqual(store.select(profile_id)['thinking_token_budget'], 4096)

    async def test_selected_model_and_workspace_reach_agent(self):
        from aiohttp.test_utils import TestClient, TestServer

        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            target = paths.workspace / 'project'
            target.mkdir()
            store = SettingsStore(paths.settings)
            profiles = configure_model(store, {'provider': 'openai', 'model': 'chosen', 'base_url': 'https://example.com', 'api_key': 'secret'})
            seen = {}
            async def agent(prompt, model, config, **kwargs):
                seen.update(model=model, workdir=config.workdir, trace_dir=config.trace_dir)
                return {'status': 'completed', 'final_answer': 'ok'}
            app = create_app(store=store, model_factory=lambda settings: settings['model'], agent_run=agent, paths=paths)
            client = TestClient(TestServer(app, host='127.0.0.1'))
            try:
                await client.start_server()
                ws = await client.ws_connect('/api/ws')
                await ws.send_json({'type': 'run', 'run_id': 'selected', 'prompt': 'hi', 'model_id': profiles['active_profile'], 'workdir': str(target)})
                self.assertEqual((await ws.receive_json())['type'], 'response')
                self.assertEqual(seen, {'model': 'chosen', 'workdir': target.resolve(), 'trace_dir': paths.workspace})
                await ws.send_json({'type': 'run', 'run_id': 'invalid', 'prompt': 'hi', 'workdir': directory})
                self.assertEqual((await ws.receive_json())['type'], 'error')
                await ws.close()
            finally:
                await client.close()

    async def test_separate_sessions_run_concurrently_on_one_connection(self):
        from aiohttp.test_utils import TestClient, TestServer

        release_first = asyncio.Event()

        async def agent(prompt, model, config, **kwargs):
            if prompt == 'first':
                await release_first.wait()
            return {'status': 'completed', 'final_answer': prompt}

        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'openai', 'model': 'test',
                                    'base_url': 'https://example.com/v1', 'api_key': 'secret'})
            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as ws:
                    await ws.send_json({'type': 'run', 'run_id': 'run-a', 'session_id': 'chat-a', 'prompt': 'first'})
                    self.assertEqual((await ws.receive_json(timeout=2))['type'], 'started')
                    await ws.send_json({'type': 'run', 'run_id': 'run-b', 'session_id': 'chat-b', 'prompt': 'second'})
                    second = await ws.receive_json(timeout=2)
                    self.assertEqual((second['run_id'], second['type']), ('run-b', 'started'))
                    second = await ws.receive_json(timeout=2)
                    self.assertEqual((second['run_id'], second['type'], second['content']),
                                     ('run-b', 'response', 'second'))
                    snapshot = await (await client.get('/api/sessions')).json()
                    self.assertEqual({row['id']: row['live'] for row in snapshot['sessions']},
                                     {'chat-a': True, 'chat-b': False})
                    release_first.set()
                    first = await ws.receive_json(timeout=2)
                    self.assertEqual((first['run_id'], first['type'], first['content']),
                                     ('run-a', 'response', 'first'))
                    snapshot = await (await client.get('/api/sessions')).json()
                    self.assertFalse(any(row['live'] for row in snapshot['sessions']))

    async def test_real_connection_reused_for_two_runs(self):
        from aiohttp.test_utils import TestClient, TestServer

        with tempfile.TemporaryDirectory() as directory:
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'openai', 'model': 'test', 'base_url': 'https://example.com/v1', 'api_key': 'secret'})
            app = create_app(store=store, model_factory=lambda _: ToolModel(), agent_run=run_agent, paths=paths)
            client = TestClient(TestServer(app, host='127.0.0.1'))
            try:
                await client.start_server()
                ws = await client.ws_connect('/api/ws')
                for run_id in ('first', 'second'):
                    await ws.send_json({'type': 'run', 'run_id': run_id, 'prompt': 'hello', 'history': []})
                    events = []
                    while True:
                        event = await asyncio.wait_for(ws.receive_json(), 3)
                        events.append(event)
                        if event.get('type') in ('response', 'error'):
                            break
                    self.assertTrue(all(e['run_id'] == run_id for e in events))
                    self.assertEqual(events[-1]['type'], 'response')
                    self.assertEqual(events[-1]['content'], 'done')
                    self.assertTrue(any(e.get('type') == 'tool_result' for e in events))
                await ws.close()
            finally:
                await client.close()


class ServerLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_serve_uses_existing_event_loop_and_cleans_up(self):
        from unittest.mock import AsyncMock, MagicMock
        from kkbot.plugins.server.websocket import serve

        runner = MagicMock()
        runner.setup = AsyncMock()
        runner.cleanup = AsyncMock()
        site = MagicMock()
        site.start = AsyncMock()
        with patch('kkbot.plugins.server.websocket.create_app'), \
                patch('kkbot.plugins.server.websocket.web.AppRunner', return_value=runner), \
                patch('kkbot.plugins.server.websocket.web.TCPSite', return_value=site):
            task = asyncio.create_task(serve(port=8765, store=None, model_factory=None, agent_run=None, paths=None))
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            site.start.assert_awaited_once()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            runner.cleanup.assert_awaited_once()
