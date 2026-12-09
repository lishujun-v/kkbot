import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.agent.service import Config, run_agent


class TraceTests(unittest.IsolatedAsyncioTestCase):
    async def test_session_records_events_and_response(self):
        class Model:
            async def complete(self, messages, tools):
                return {'role': 'assistant', 'content': 'hello'}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'system_prompt.md').write_text('test')
            result = await run_agent('question', Model(), Config(data_dir=root, workdir=root, run_id='trace-test'))
            self.assertEqual(result['status'], 'completed')
            path = root / 'sessions' / 'trace-test.jsonl'
            events = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(events[0]['prompt'], 'question')
            self.assertTrue(any(e.get('node') == 'llm' and e['status'] == 'running' for e in events))
            self.assertEqual(events[-1]['response'], 'hello')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    async def test_cancelled_session_is_recorded(self):
        started = asyncio.Event()
        class Model:
            async def complete(self, messages, tools):
                started.set()
                await asyncio.Event().wait()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = asyncio.create_task(run_agent('question', Model(), Config(data_dir=root, workdir=root, run_id='cancel-test')))
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            events = [json.loads(line) for line in (root / 'sessions' / 'cancel-test.jsonl').read_text().splitlines()]
            self.assertEqual(events[-1]['status'], 'cancelled')
