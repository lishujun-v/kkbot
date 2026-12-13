import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import WSMsgType

from kkbot.plugins import DEFAULT_PLUGINS, CatalogPlugin, WorkspaceFilesPlugin
from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.inbox.main import Inbox
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.tools.files.main import _read
from kkbot.plugins.tools.registry import ToolRegistry, create_dispatch
from kkbot.plugins.message_processor.main import MessageProcessor, execute_agent
from kkbot.plugins.outbox.main import Outbox
from kkbot.plugins.session import SessionStore
from tests.server_helpers import running_app


class RuntimeDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_run_restores_completed_round_for_next_message(self):
        class Model:
            def __init__(self):
                self.calls = 0
                self.waiting = asyncio.Event()

            async def complete(self, messages, tools):
                self.calls += 1
                if self.calls == 1:
                    return {'role': 'assistant', 'content': '先查看文件', 'tool_calls': [
                        {'id': 'one', 'type': 'function', 'function': {
                            'name': 'read_file', 'arguments': '{"path":"note.md"}'}}]}
                self.waiting.set()
                await asyncio.Event().wait()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'note.md').write_text('important result')
            store, inbox, outbox = SessionStore(root), Inbox(), Outbox()
            model = Model()
            seen = []
            async def execute(prompt, history, model_arg, workdir, emit, run_id):
                if run_id == 'second':
                    seen.extend(history)
                    emit({'type': 'response', 'content': '继续处理'})
                    return
                await execute_agent(run_agent, SimpleNamespace(data=root, workspace=root), None,
                                    prompt, history, model_arg, root, emit, run_id)
            processor = MessageProcessor(inbox, outbox, execute, store)
            processor.submit(run_id='first', session_id='s', prompt='检查文件', history=[], model=model, workdir=root)
            await asyncio.wait_for(model.waiting.wait(), 2)
            self.assertTrue(processor.cancel('first'))
            processor.submit(run_id='second', session_id='s', prompt='继续', history=[], model=None, workdir=root)
            for _ in range(100):
                if seen:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(seen[0], {'role': 'user', 'content': '检查文件'})
            self.assertEqual(seen[1]['tool_calls'][0]['id'], 'one')
            self.assertIn('important result', seen[2]['content'])
            self.assertIn('停止', seen[3]['content'])
            await inbox.close()
            store.close()
            reopened = SessionStore(root)
            reopened.start('s', 'third', 'next', None, '')
            self.assertIn('important result', reopened.history_before('s', 'third')[2]['content'])
            reopened.close()

    async def test_timeout_reports_current_stage(self):
        events = []
        budgets = []
        async def agent(prompt, model, config, *, observe, history):
            budgets.append(config.timeout_seconds)
            observe({'node': 'llm', 'parent': 'loop', 'status': 'running'})
            observe({'type': 'tool_start', 'tool': 'bash', 'call_id': '1'})
            observe({'node': 'bash', 'parent': 'loop', 'status': 'cancelled'})
            return {'status': 'stopped', 'stop_reason': 'timeout'}
        paths = SimpleNamespace(data=Path('.'), workspace=Path('.'))
        await execute_agent(agent, paths, None, 'test', [], None, Path('.'), events.append)
        self.assertEqual(budgets, [10800])
        self.assertEqual(events[-1]['message'], '任务整体执行超时（3 小时），当前阶段：工具执行：bash')

    async def test_tool_start_is_delivered_while_handler_is_running_and_cancelled_on_timeout(self):
        outbox, registry = Outbox(), ToolRegistry()
        started = asyncio.Event()
        async def slow():
            started.set()
            await asyncio.Event().wait()
        registry.register('slow', 'slow tool', {'type': 'object', 'properties': {}}, slow)
        dispatch = create_dispatch(SimpleNamespace(emit=outbox.publish), registry)
        state = {'last_model_result': {'tool_calls': [{'id': '1', 'function': {'name': 'slow', 'arguments': '{}'}}]}}
        task = asyncio.create_task(dispatch(state))
        event = await asyncio.wait_for(outbox.receive(), 1)
        self.assertEqual(event['type'], 'tool_start')
        await asyncio.wait_for(started.wait(), 1)
        self.assertFalse(task.done())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        result = await asyncio.wait_for(outbox.receive(), 1)
        self.assertEqual(result['type'], 'tool_result')
        self.assertTrue(result['content']['cancelled'])

    async def test_parallel_calls_preserve_result_ids_and_respect_serial_barriers(self):
        registry, events, order = ToolRegistry(), [], []
        schema = {'type': 'object'}
        finished_fast = asyncio.Event()

        async def slow():
            order.append('slow started')
            await finished_fast.wait()
            order.append('slow finished')
            return {'value': 'slow'}

        async def fast():
            order.append('fast finished')
            return {'value': 'fast'}

        async def write():
            order.append('write finished')
            return {}

        def emit(event):
            events.append(event)
            if event['type'] == 'tool_result' and event['call_id'] == 'fast':
                finished_fast.set()

        registry.register('slow', 'slow', schema, slow, parallel_safe=True)
        registry.register('fast', 'fast', schema, fast, parallel_safe=True)
        registry.register('write', 'write', schema, write)
        dispatch = create_dispatch(SimpleNamespace(emit=emit), registry)
        calls = [{'id': call_id, 'function': {'name': name, 'arguments': '{}'}}
                 for call_id, name in (('slow', 'slow'), ('fast', 'fast'), ('write', 'write'), ('last', 'fast'))]
        result = await asyncio.wait_for(dispatch({'last_model_result': {'tool_calls': calls}}), 2)
        self.assertEqual(order, ['slow started', 'fast finished', 'slow finished', 'write finished', 'fast finished'])
        self.assertEqual([event['call_id'] for event in events if event['type'] == 'tool_result'],
                         ['fast', 'slow', 'write', 'last'])
        self.assertEqual([message['tool_call_id'] for message in result.append['messages']],
                         ['slow', 'fast', 'write', 'last'])

    async def test_cancelling_parallel_batch_cleans_up_all_started_tools(self):
        registry, events = ToolRegistry(), []
        started = {name: asyncio.Event() for name in ('first', 'second')}
        stopped = set()

        async def slow(name):
            started[name].set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.add(name)

        registry.register('slow', 'slow', {'type': 'object'}, slow, parallel_safe=True)
        dispatch = create_dispatch(SimpleNamespace(emit=events.append), registry)
        calls = [{'id': name, 'function': {'name': 'slow', 'arguments': json.dumps({'name': name})}}
                 for name in started]
        task = asyncio.create_task(dispatch({'last_model_result': {'tool_calls': calls}}))
        try:
            await asyncio.wait_for(asyncio.gather(*(flag.wait() for flag in started.values())), 2)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(stopped, set(started))
        self.assertEqual({event['call_id'] for event in events if event.get('content', {}).get('cancelled')},
                         set(started))

    async def test_queued_session_uses_completed_server_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp))
            inbox, outbox = Inbox(), Outbox()
            first_started, release_first, second_finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
            histories = {}

            async def execute(prompt, history, model, workdir, emit, run_id):
                histories[run_id] = history
                if run_id == 'one':
                    first_started.set()
                    await release_first.wait()
                emit({'type': 'response', 'content': 'answer ' + run_id})
                if run_id == 'two':
                    second_finished.set()

            processor = MessageProcessor(inbox, outbox, execute, store)
            processor.submit(run_id='one', session_id='s', prompt='first', history=[], model=None, workdir=tmp)
            await asyncio.wait_for(first_started.wait(), 1)
            processor.submit(run_id='two', session_id='s', prompt='second', history=[], model=None, workdir=tmp)
            release_first.set()
            await asyncio.wait_for(second_finished.wait(), 1)
            self.assertEqual(histories['two'], [{'role': 'user', 'content': 'first'},
                                               {'role': 'assistant', 'content': 'answer one'}])
            self.assertFalse(processor.persisted)
            self.assertFalse(processor.session_ids)
            await inbox.close()
            store.close()

    async def test_mixed_tool_results_are_available_in_next_iteration(self):
        class Model:
            async def complete(self, messages, tools):
                if messages[-1]['role'] == 'tool':
                    return {'role': 'assistant', 'content': 'done'}
                calls = [('unknown', '{}'), ('bash', 'broken'), ('read_file', '{"path":"note.md"}'),
                         ('list_tools', '{}')]
                return {'role': 'assistant', 'tool_calls': [
                    {'type': 'function', 'id': str(i), 'function': {'name': name, 'arguments': args}}
                    for i, (name, args) in enumerate(calls)]}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'note.md').write_text('hello')
            result = await run_agent('test', Model(), Config(data_dir=root, workdir=root),
                                     plugins=(*DEFAULT_PLUGINS, CatalogPlugin))
        self.assertEqual(result['iteration'], 2)
        outputs = [m for m in result['messages'] if m['role'] == 'tool']
        self.assertEqual([m['tool_call_id'] for m in outputs], ['0', '1', '2', '3'])
        unknown, invalid, read, catalog = [json.loads(m['content']) for m in outputs]
        self.assertIn('error', unknown)
        self.assertIn('error', invalid)
        self.assertEqual(read['text'], 'hello')
        self.assertTrue({'bash', 'subagent', 'list_tools', 'read_file', 'list_dir', 'write_file', 'edit_file'} <= {t['name'] for t in catalog['tools']})

    async def test_bash_timeout_returns_partial_output_to_model_and_loop_continues(self):
        class Model:
            def __init__(self): self.tool_result = None
            async def complete(self, messages, tools):
                if messages[-1]['role'] == 'tool':
                    self.tool_result = json.loads(messages[-1]['content'])
                    return {'role': 'assistant', 'content': 'Command timed out; partial output received.'}
                return {'role': 'assistant', 'tool_calls': [{'id': 'slow', 'type': 'function',
                    'function': {'name': 'bash', 'arguments': json.dumps({'command': 'printf partial; sleep 10', 'timeout': 1})}}]}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model, events = Model(), []
            result = await run_agent('test', model, Config(data_dir=root, workdir=root, timeout_seconds=5), observe=events.append)
        self.assertEqual(result['status'], 'completed')
        self.assertTrue(model.tool_result['timed_out'])
        self.assertEqual(model.tool_result['stdout'], 'partial')
        self.assertTrue(next(e for e in events if e.get('type') == 'tool_result')['content']['timed_out'])

    async def test_timeout_at_eighth_round_allows_recovery_and_more_tool_calls(self):
        class Model:
            def __init__(self): self.calls = 0
            async def complete(self, messages, tools):
                self.calls += 1
                if self.calls == 9:
                    self.assert_timeout = json.loads(messages[-1]['content'])['timed_out']
                if self.calls == 11:
                    return {'role': 'assistant', 'content': 'completed'}
                command = 'sleep 10' if self.calls == 8 else f'printf %s round-{self.calls}'
                return {'role': 'assistant', 'tool_calls': [{'id': str(self.calls), 'type': 'function',
                    'function': {'name': 'bash', 'arguments': json.dumps({'command': command, 'timeout': 1})}}]}

        with tempfile.TemporaryDirectory() as tmp:
            root, model = Path(tmp), Model()
            result = await run_agent('test', model, Config(data_dir=root, workdir=root, timeout_seconds=10))
        self.assertTrue(model.assert_timeout)
        self.assertEqual(result['iteration'], 11)
        self.assertEqual(result['status'], 'completed')

    async def test_hanging_plugin_times_out_without_aborting_other_calls(self):
        registry = ToolRegistry()
        async def slow(): await asyncio.Event().wait()
        async def ok(): return {'value': 'ok'}
        registry.register('slow', 'slow', {'type': 'object'}, slow, parallel_safe=True)
        registry.register('ok', 'ok', {'type': 'object'}, ok, parallel_safe=True)
        events = []
        dispatch = create_dispatch(SimpleNamespace(emit=events.append, tool_timeout_seconds=0.02), registry)
        calls = [{'id': name, 'function': {'name': name, 'arguments': '{}'}} for name in ('slow', 'ok')]
        result = await dispatch({'last_model_result': {'tool_calls': calls}})
        messages = result.append['messages']
        self.assertTrue(json.loads(messages[0]['content'])['timed_out'])
        self.assertEqual(json.loads(messages[1]['content'])['value'], 'ok')
        self.assertEqual([e['tool'] for e in events if e['type'] == 'tool_result'], ['ok', 'slow'])
        self.assertTrue(next(e for e in events if e.get('tool') == 'slow' and e['type'] == 'tool_result')['content']['timed_out'])

    async def test_deadline_interrupts_model_and_finishes_trace(self):
        class HangingModel:
            async def complete(self, messages, tools):
                await asyncio.Event().wait()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = await asyncio.wait_for(run_agent('test', HangingModel(),
                Config(data_dir=root, workdir=root, timeout_seconds=0.08, run_id='slow')), 2)
            events = [json.loads(line) for line in (root / 'sessions/slow.jsonl').read_text().splitlines()]
        self.assertEqual(result['stop_reason'], 'timeout')
        self.assertEqual(events[-1]['error'], 'timeout')
        self.assertTrue(any(e.get('node') == 'llm' and e['status'] == 'cancelled' for e in events))

    async def test_queue_bounds_and_shutdown(self):
        inbox = Inbox(capacity=1)
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def hang():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        inbox.submit('first', hang)
        await asyncio.wait_for(started.wait(), 1)
        self.assertEqual(inbox.submit('second', hang), 1)
        with self.assertRaisesRegex(ValueError, '已满'):
            inbox.submit('third', hang)
        await inbox.close()
        self.assertTrue(cancelled.is_set())
        self.assertFalse(inbox.ids)

    async def test_socket_drains_two_frames_after_first_fails(self):
        received_second = asyncio.Event()
        order = []

        async def execute(prompt, model, config, **kwargs):
            order.append(prompt)
            if prompt == 'one':
                await received_second.wait()
                raise ValueError('first failed')
            return {'status': 'completed', 'final_answer': 'ok'}

        class Socket:
            def __init__(self):
                self.events = []
                self.done = asyncio.Event()

            async def prepare(self, request):
                pass

            async def __aiter__(self):
                for ident in ('one', 'two'):
                    yield SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(
                        {'type': 'run', 'run_id': ident, 'prompt': ident}))
                await asyncio.wait_for(self.done.wait(), 2)

            async def send_json(self, event):
                self.events.append((event['run_id'], event['type']))
                if event['type'] == 'queued':
                    received_second.set()
                if event['type'] == 'response':
                    self.done.set()

        store = SimpleNamespace(load=lambda: {'api_key': 'test', 'model': 'test'})
        with tempfile.TemporaryDirectory() as root:
            paths = SimpleNamespace(data=Path(root), workspace=Path(root))
            app = create_app(store=store, model_factory=lambda _: None, agent_run=execute, paths=paths)
            handler = next(r.handler for r in app.router.routes() if r.resource.canonical == '/api/ws')
            sock = Socket()
            async with running_app(app):
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=sock):
                    await handler(None)
        self.assertEqual(order, ['one', 'two'])
        self.assertEqual(sock.events, [('two', 'queued'), ('one', 'error'), ('two', 'response')])

    def test_read_file_scope_and_utf8_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'note').write_text('好' * 10000)
            (root / 'link').symlink_to(root / 'note')
            truncated = _read(root, 'note')
            self.assertTrue(truncated['truncated'])
            self.assertEqual(truncated['text'], '好' * (16384 // 3))
            for path in ('../outside', 'sessions/x.jsonl', '/etc/passwd', 'link'):
                with self.assertRaises((OSError, ValueError)):
                    _read(root, path)
