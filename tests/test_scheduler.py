import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

from kkbot.plugins.scheduler import Scheduler
from kkbot.plugins.session import SessionStore
from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.server.websocket import create_app
from aiohttp import web
from types import SimpleNamespace


class Settings:
    def load(self):
        return {'model': 'test', 'api_key': 'test'}

    def select(self, model_id):
        return self.load()


class SchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_server_starts_and_closes_scheduler(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner = web.AppRunner(create_app(store=Settings(), model_factory=lambda _: None,
                agent_run=None, paths=SimpleNamespace(workspace=root, data=root)))
            await runner.setup()
            self.assertIsNotNone(next((task for task in asyncio.all_tasks()
                                       if task.get_name() == 'kkbot-scheduler'), None))
            await runner.cleanup()
            self.assertFalse(any(task.get_name() == 'kkbot-scheduler' and not task.done()
                                 for task in asyncio.all_tasks()))

    async def test_agent_can_create_a_schedule(self):
        class Model:
            async def complete(self, messages, tools):
                if messages[-1]['role'] == 'tool':
                    self.result = json.loads(messages[-1]['content'])
                    return {'role': 'assistant', 'content': 'scheduled'}
                return {'role': 'assistant', 'tool_calls': [{'id': 'schedule', 'type': 'function',
                    'function': {'name': 'schedule_task', 'arguments': json.dumps({
                        'action': 'create', 'prompt': 'check status', 'delay_seconds': 300})}}]}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SessionStore(root)
            scheduler = Scheduler(store, None, lambda settings: None, Settings(), root, {})
            model = Model()
            result = await run_agent('schedule this', model,
                Config(data_dir=root, workdir=root, scheduler=scheduler))
            self.assertEqual(result['final_answer'], 'scheduled')
            self.assertEqual(scheduler.list()[0]['prompt'], 'check status')
            self.assertEqual(model.result['id'], scheduler.list()[0]['id'])
            await scheduler.close()
            store.close()

    async def test_persists_and_executes_one_shot_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SessionStore(root)
            finished = asyncio.Event()

            async def execute(prompt, history, model, workdir, emit, run_id):
                emit({'type': 'response', 'content': 'done ' + prompt})
                finished.set()

            first = Scheduler(store, execute, lambda settings: None, Settings(), root, {})
            job = first.create({'prompt': 'hello', 'next_at': time.time() + .05})
            store.close()
            store = SessionStore(root)
            scheduler = Scheduler(store, execute, lambda settings: None, Settings(), root, {})
            await scheduler.start()
            await asyncio.wait_for(finished.wait(), 2)
            self.assertEqual(store.get(job['session_id'])['runs'][0]['status'], 'completed')
            self.assertEqual(scheduler.list()[0]['enabled'], 0)
            await scheduler.close()
            store.close()

    async def test_interval_skips_missed_occurrences_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SessionStore(root)
            scheduler = Scheduler(store, None, lambda settings: None, Settings(), root, {})
            job = scheduler.create({'prompt': 'repeat', 'next_at': time.time() + 120, 'interval_seconds': 60})
            self.assertEqual(scheduler.list()[0]['id'], job['id'])
            with self.assertRaises(ValueError):
                scheduler.create({'prompt': 'x', 'next_at': time.time(), 'interval_seconds': 1})
            scheduler.delete(job['id'])
            self.assertEqual(scheduler.list(), [])
            await scheduler.close()
            store.close()
