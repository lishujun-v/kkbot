from tests.model_helpers import configure_model
import asyncio
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer
from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.session import SessionStore
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore


class SessionStoreTests(unittest.TestCase):
    def test_persistence_rename_search_delete_and_interruption(self):
        with tempfile.TemporaryDirectory() as root:
            store = SessionStore(Path(root))
            store.start('s', 'r', 'hello', None, root)
            store.event('r', {'type': 'started'})
            store.event('r', {'type': 'tool_result', 'content': {'stdout': 'ok'}})
            store.close()
            store = SessionStore(Path(root))
            run = store.get('s')['runs'][0]
            self.assertEqual(run['status'], 'interrupted')
            self.assertEqual(run['events'][-1]['content']['stdout'], 'ok')
            store.rename('s', 'New title')
            self.assertEqual(store.list('title')[0]['id'], 's')
            store.delete('s')
            self.assertEqual(store.list(), [])
            store.close()


class SessionProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_replay_keeps_cursor_and_full_log(self):
        with tempfile.TemporaryDirectory() as root:
            store = SessionStore(root)
            self.addCleanup(store.close)
            store.start('s', 'r', 'hello', None, root)
            delta = {'type': 'model_delta', 'kind': 'thinking', 'iteration': 1}
            store.event('r', {**delta, 'content': 'a'})
            _, seq = store.append_event('r', {**delta, 'content': 'b'})
            store.event('r', {'type': 'round_checkpoint', 'messages': [{'role': 'user', 'content': 'hello'}]})
            store.event('r', {'type': 'plan_step_report'})
            store.event('r', {**delta, 'kind': 'content', 'content': 'c'})
            store.event('r', {**delta, 'kind': 'content', 'content': 'd', 'iteration': 2})
            events = (await store.display('s'))['runs'][0]['events']
            self.assertEqual([e['content'] for e in events], ['ab', 'c', 'd'])
            self.assertEqual(events[0]['event_seq'], seq)
            store.event('r', {'type': 'response', 'content': 'done'})
            self.assertEqual([e['type'] for e in store.events_after('r', events[-1]['event_seq'])], ['response'])
            self.assertEqual(len(store.get('s')['runs'][0]['events']), 7)

    async def test_selected_task_mode_reaches_model_and_session_history(self):
        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            settings = SettingsStore(paths.settings)
            configure_model(settings, {'provider': 'openai', 'model': 'test',
                                       'base_url': 'https://example.com', 'api_key': 'secret'})
            system_prompts = []

            class Model:
                async def complete(self, messages, tools):
                    system_prompts.append(messages[0]['content'])
                    return {'role': 'assistant', 'content': 'ok'}

            app = create_app(store=settings, model_factory=lambda _: Model(), agent_run=run_agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as ws:
                    for index, mode in enumerate(({'task_mode': 'code'}, {'task_mode': 'research'}, {})):
                        run_id = f'run-{index}'
                        await ws.send_json({'type': 'run', 'run_id': run_id, 'session_id': 'session1',
                                            'prompt': f'task {index}', **mode})
                        while True:
                            event = await ws.receive_json(timeout=5)
                            if event.get('type') in ('response', 'error'):
                                self.assertEqual(event['type'], 'response', event)
                                break
                    await ws.send_json({'type': 'run', 'run_id': 'invalid', 'session_id': 'session1',
                                        'prompt': 'invalid', 'task_mode': 'other'})
                    invalid = await ws.receive_json(timeout=5)
                    self.assertEqual(invalid['type'], 'error')
                    self.assertEqual(invalid['message'], '任务模式无效')

                response = await client.get('/api/sessions/session1')
                self.assertEqual([run['task_mode'] for run in (await response.json())['runs']],
                                 ['code', 'research', 'general'])
                self.assertIn('本次任务使用代码模式', system_prompts[0])
                self.assertIn('本次任务使用调研模式', system_prompts[1])
                self.assertNotIn('本次任务使用', system_prompts[2])

    async def test_code_workflow_resumes_through_websocket(self):
        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            settings = SettingsStore(paths.settings)
            configure_model(settings, {'provider': 'openai', 'model': 'test',
                                       'base_url': 'https://example.com', 'api_key': 'secret'})
            waiting = asyncio.Event()
            prompts = []

            class Model:
                async def complete(self, messages, tools):
                    prompts.append(messages[0]['content'])
                    if messages[-1].get('role') == 'tool':
                        waiting.set()
                        await asyncio.Future()
                    if messages[-1].get('content') == '继续':
                        return {'role': 'assistant', 'content': '已恢复'}
                    return {'role': 'assistant', 'content': None, 'tool_calls': [{
                        'id': 'workflow', 'type': 'function', 'function': {
                            'name': 'load_playbook', 'arguments': '{"name":"bug-fix"}'}}]}

            app = create_app(store=settings, model_factory=lambda _: Model(), agent_run=run_agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as ws:
                    await ws.send_json({'type': 'run', 'run_id': 'old', 'session_id': 'session1',
                                        'prompt': '修复回归', 'task_mode': 'code'})
                    await asyncio.wait_for(waiting.wait(), 5)
                    await ws.send_json({'type': 'cancel', 'run_id': 'old'})
                    while (event := await ws.receive_json(timeout=5)).get('type') != 'cancelled':
                        self.assertNotEqual(event.get('type'), 'error', event)
                    await ws.send_json({'type': 'run', 'run_id': 'new', 'session_id': 'session1',
                                        'prompt': '继续', 'task_mode': 'code'})
                    while (event := await ws.receive_json(timeout=5)).get('type') not in ('response', 'error'):
                        pass
                    self.assertEqual(event.get('content'), '已恢复', event)
                response = await client.get('/api/sessions/session1')
                old, new = (await response.json())['runs']
                for run, source in ((old, 'tool'), (new, 'resume')):
                    workflow = next(e for e in run['events'] if e.get('type') == 'code_workflow_selected')
                    self.assertEqual((workflow['name'], workflow['source']), ('bug-fix', source))
            self.assertIn('Active code playbook: bug-fix', prompts[-1])

    async def test_projects_persist_and_project_workspace_reaches_agent(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / 'project'
            project.mkdir()
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            settings = SettingsStore(paths.settings)
            configure_model(settings, {'provider':'openai', 'model':'test', 'base_url':'https://example.com', 'api_key':'secret'})
            seen = []
            async def agent(prompt, model, config, **kwargs):
                seen.append(config.workdir)
                return {'status': 'completed', 'final_answer': 'ok'}
            client = TestClient(TestServer(create_app(store=settings, model_factory=lambda _: None, agent_run=agent, paths=paths), host='127.0.0.1'))
            await client.start_server()
            try:
                response = await client.post('/api/projects', json={'path': str(project)})
                self.assertEqual(response.status, 201)
                item = await response.json()
                self.assertEqual((await client.post('/api/projects', json={'path': str(project)})).status, 400)
                session = await (await client.post('/api/sessions', json={'project_id': item['id']})).json()
                ws = await client.ws_connect('/api/ws')
                await ws.send_json({'type':'run', 'run_id':'project-run', 'session_id':session['id'], 'prompt':'hello', 'workdir':str(project)})
                while (event := await ws.receive_json())['type'] not in ('response', 'error'):
                    pass
                self.assertEqual(event['type'], 'response')
                self.assertEqual(seen, [project.resolve()])
                self.assertEqual((await (await client.get('/api/sessions/' + session['id'])).json())['project_id'], item['id'])
                await ws.close()
                await client.delete('/api/projects/' + item['id'])
                self.assertIsNone((await (await client.get('/api/sessions/' + session['id'])).json())['project_id'])
                self.assertTrue(project.is_dir())
            finally:
                await client.close()

    async def test_cancel_and_restore(self):
        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            settings = SettingsStore(paths.settings)
            configure_model(settings, {'provider':'openai', 'model':'test', 'base_url':'https://example.com', 'api_key':'secret'})
            entered = asyncio.Event()
            cancelled = asyncio.Event()
            async def agent(*args, **kwargs):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            client = TestClient(TestServer(create_app(store=settings, model_factory=lambda _: None, agent_run=agent, paths=paths), host='127.0.0.1'))
            await client.start_server()
            try:
                ws = await client.ws_connect('/api/ws')
                await ws.send_json({'type':'run', 'run_id':'run1', 'session_id':'session1', 'prompt':'hello'})
                started = await ws.receive_json()
                self.assertEqual(started['type'], 'started')
                # started 事件早于 Agent 真正开始执行；等 Agent 进入后再取消，
                # 否则取消可能落在启动前的准备阶段，Agent 根本不会被调用。
                await asyncio.wait_for(entered.wait(), 5)
                await ws.send_json({'type':'cancel', 'run_id':'run1'})
                stopped = await ws.receive_json()
                self.assertEqual(stopped['type'], 'cancelled')
                await asyncio.wait_for(cancelled.wait(), 2)
                response = await client.get('/api/sessions/session1')
                body = await response.json()
                self.assertEqual(body['runs'][0]['status'], 'cancelled')
                self.assertEqual(body['runs'][0]['events'][-1]['type'], 'cancelled')
                self.assertEqual(body['runs'][0]['events'][0]['timestamp'], started['timestamp'])
                self.assertEqual(body['runs'][0]['events'][-1]['timestamp'], stopped['timestamp'])
                await ws.close()
            finally:
                await client.close()

    async def test_profile_default_and_delete(self):
        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            settings = SettingsStore(paths.settings)
            first = configure_model(settings, {'provider':'openai','model':'one','base_url':'https://example.com','api_key':'a'})['active_profile']
            result = configure_model(settings, {'provider':'openai','model':'two','base_url':'https://example.com','api_key':'b'})
            second = next(profile['id'] for profile in result['profiles'] if profile['model'] == 'two')
            client = TestClient(TestServer(create_app(store=settings, model_factory=lambda _: None, agent_run=None, paths=paths), host='127.0.0.1'))
            await client.start_server()
            try:
                result = await (await client.post(f'/api/profiles/{first}/default')).json()
                self.assertEqual(result['active_profile'], first)
                result = await (await client.delete(f'/api/profiles/{first}')).json()
                self.assertEqual(result['active_profile'], second)
                await client.delete(f'/api/profiles/{second}')
                self.assertEqual(settings.profiles()['profiles'], [])
                self.assertEqual(settings.load()['model'], '')
            finally:
                await client.close()
