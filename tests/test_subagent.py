import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.agent.service import Config, run_agent


class SubagentTests(unittest.IsolatedAsyncioTestCase):
    async def test_child_runs_and_returns_result_to_parent(self):
        class Model:
            async def complete(self, messages, tools):
                user = next(m['content'] for m in messages if m['role'] == 'user')
                names = {x['function']['name'] for x in tools}
                if user == 'child task':
                    self.child_tools = names
                    return {'role': 'assistant', 'content': 'child answer'}
                if messages[-1]['role'] == 'tool':
                    self.result = json.loads(messages[-1]['content'])
                    return {'role': 'assistant', 'content': 'parent answer'}
                return {'role': 'assistant', 'tool_calls': [{'id': 'c', 'type': 'function',
                    'function': {'name': 'subagent', 'arguments': '{"task":"child task"}'}}]}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = Model()
            events = []
            result = await run_agent('parent', model, Config(data_dir=root, workdir=root), observe=events.append)
        self.assertEqual(result['final_answer'], 'parent answer')
        self.assertEqual(model.result['answer'], 'child answer')
        self.assertEqual(model.result['status'], 'completed')
        self.assertNotIn('subagent', model.child_tools)
        self.assertTrue(any(event.get('type') == 'subagent_event' for event in events))

    async def test_cancelling_parent_cancels_child(self):
        started, cancelled = asyncio.Event(), asyncio.Event()

        class Model:
            async def complete(self, messages, tools):
                if messages[-1]['content'] == 'child':
                    started.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        cancelled.set()
                return {'role': 'assistant', 'tool_calls': [{'id': 'c', 'type': 'function',
                    'function': {'name': 'subagent', 'arguments': '{"task":"child"}'}}]}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = asyncio.create_task(run_agent('parent', Model(), Config(data_dir=root, workdir=root)))
            await asyncio.wait_for(started.wait(), 2)
            run.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await run
            self.assertTrue(cancelled.is_set())
