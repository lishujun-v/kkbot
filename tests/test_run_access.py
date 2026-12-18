"""Two independent clients sharing one persisted execution."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.messaging.run_access import RUN_ACCESS
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize


async def until(ws, kind):
    async def read():
        while True:
            event = await ws.receive_json()
            if event['type'] == kind:
                return event
            if event['type'] == 'error':
                raise AssertionError(event)
    return await asyncio.wait_for(read(), 4)


class RunAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_subscribers_share_settings_and_one_approval(self):
        executions = []
        finish = asyncio.Event()

        async def agent(prompt, model, config, **kwargs):
            executions.append(config.run_id)
            approved = await config.approval('pwd', config.workdir, 'check workspace')
            await finish.wait()
            return {'status': 'completed', 'final_answer': str(approved)}

        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'mock'})
            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                first = await client.ws_connect('/api/ws')
                second = await client.ws_connect('/api/ws')
                run = dict(run_id='shared', session_id='chat')
                await first.send_json(dict(run, type='run', prompt='hello', execution_mode='ask'))
                pending = await until(first, 'approval_request')
                update = dict(run, type='update_run_settings', request_id='change', settings={'task_mode': 'code'})
                await second.send_json(update)
                await until(second, 'run_settings_error')
                await second.send_json(dict(run, type='resume', after=0))
                replay = await until(second, 'approval_request')
                self.assertEqual(replay['request_id'], pending['request_id'])
                await until(second, 'attached')
                await second.send_json(update)
                changed = await until(first, 'run_settings_changed')
                self.assertEqual(changed['task_mode'], 'code')
                self.assertEqual(changed, await until(second, 'run_settings_changed'))
                decision = dict(run, type='approval_decision', request_id=pending['request_id'])
                await first.send_json(dict(decision, approved=True))
                resolved = await until(second, 'approval_resolved')
                self.assertTrue(resolved['approved'])
                self.assertEqual(resolved, await until(first, 'approval_resolved'))
                await second.send_json(dict(decision, approved=False))
                await until(second, 'approval_error')
                await first.close()
                finish.set()
                result = await until(second, 'response')
                self.assertEqual(result['content'], 'True')
                await second.close()
                third = await client.ws_connect('/api/ws')
                await third.send_json(dict(run, type='resume', after=resolved['event_seq']))
                self.assertEqual((await until(third, 'response'))['event_seq'], result['event_seq'])
                self.assertEqual(executions, ['shared'])
                await third.close()

    async def test_non_socket_adapter_can_resume_and_answer_desktop_task(self):
        runtimes = []
        async def agent(prompt, model, config, **kwargs):
            answer = await config.ask_user({'question': 'Which one?', 'type': 'text'})
            return {'status': 'completed', 'final_answer': answer}

        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'mock'})
            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths,
                             inspection={'attach': lambda name, runtime, scope: runtimes.append(runtime)})
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                access = runtimes[0].get_service(RUN_ACCESS)
                events = []
                peer = access.connect(events.append)
                run = dict(run_id='portable', session_id='chat')
                with self.assertRaisesRegex(ValueError, '同源'):
                    await peer.dispatch(dict(run, type='run', prompt='hello', workspace_context={}))
                ws = await client.ws_connect('/api/ws')
                await ws.send_json(dict(run, type='run', prompt='hello'))
                question = await until(ws, 'user_question')
                await peer.dispatch(dict(run, type='resume', after=question['event_seq']))
                self.assertEqual([event['type'] for event in events], ['attached'])
                await peer.dispatch(dict(run, type='user_answer', request_id=question['request_id'], answer='A'))
                self.assertEqual((await until(ws, 'response'))['content'], 'A')
                self.assertEqual(events[-1]['type'], 'response')
                await ws.close()
            with self.assertRaisesRegex(ValueError, '关闭'):
                await peer.dispatch(dict(run, type='resume'))

    async def test_http_safe_run_uses_shared_input_validation(self):
        async def agent(prompt, model, config, **kwargs):
            return {'status': 'completed', 'final_answer': prompt}

        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'mock'})
            app = create_app(store=store, model_factory=lambda _: None, agent_run=agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                bad = await client.post('/api/run', json={'prompt': 'hi', 'execution_mode': 'auto'})
                self.assertEqual(bad.status, 400)
                result = await client.post('/api/run', json={'prompt': 'hi'})
                self.assertEqual(result.status, 200)
                self.assertEqual(json.loads((await result.text()).splitlines()[-1])['content'], 'hi')
