import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from kkbot.plugins.agent.context.memory.knowledge import maintain_knowledge
from kkbot.plugins.connectivity.catalog.main import CatalogPlugin, DIRECTORIES
from kkbot.plugins.connectivity.devices.main import Devices
from kkbot.plugins.materials import MaterialsPlugin
from kkbot.plugins.scheduler import Scheduler
from kkbot.plugins.sessions.session.main import SessionStore


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.workspace = root / 'workspace'
        self.workspace.mkdir()
        self.sessions = SessionStore(self.workspace)
        self.addCleanup(self.sessions.close)
        self.catalog = CatalogPlugin({}, workspace=self.workspace, sessions=self.sessions)
        self.devices = self.catalog.devices = Devices(root / 'devices')
        self.addCleanup(self.devices.close)
        self.catalog.materials = MaterialsPlugin({}, data_dir=root)
        for key in ('one', 'two'):
            self.devices.bind(key, key, False)

    async def request(self, op='knowledge', key='one', **fields):
        return await self.catalog.request(key, dict(type='catalog', op=op, id='a'*32, **fields))

    async def test_knowledge(self):
        self.devices.set_permission('one', 'files', True)
        self.assertTrue((await self.request())['error'])
        self.devices.set_permission('one', 'knowledge', True)
        self.assertTrue((await self.request(key='two'))['error'])
        self.assertTrue((await self.request('directory'))['error'])
        notes = self.catalog.materials.directory
        a, b = [maintain_knowledge(notes, 'add', content=x, source='/private')['node_id']
                for x in ('编码器', '解码器')]
        maintain_knowledge(notes, 'link', node_id=a, related_id=b, relation='连接')
        self.assertEqual((await self.request(query='编码'))['items'][0]['node'], a)
        detail = await self.request(node=b)
        self.assertNotIn('/private', str(detail))
        self.assertEqual(detail['content'], '解码器')
        self.assertFalse(detail['items'][0]['outgoing'])
        self.assertEqual(detail['items'][0]['node'], a)
        for fields in [dict(query='x'*129), dict(node=-1), dict(after=True)]:
            self.assertTrue((await self.request(**fields))['error'])
        pending = asyncio.create_task(self.request())
        await asyncio.sleep(0)
        self.devices.set_permission('one', 'knowledge', False)
        self.assertTrue((await pending)['error'])

    async def test_mobile_note_import_uses_separate_permission_and_deduplicates(self):
        op = 'knowledge_import'
        fields = dict(content='可查证的测试资料')
        self.devices.set_permission('one', 'knowledge', True)
        self.assertTrue((await self.request(op, **fields))['error'])
        self.devices.set_permission('one', 'knowledge_import', True)
        self.assertTrue((await self.request(op, key='two', **fields))['error'])
        for bad in [dict(content=' '), dict(content='x'*3001), dict(content='null\0byte'),
                    dict(fields, category='injected')]:
            self.assertTrue((await self.request(op, **bad))['error'])
        saved = await self.request(op, **fields)
        self.assertTrue(saved['created'])
        duplicate = await self.request(op, **fields)
        self.assertFalse(duplicate['created'])
        self.assertEqual(duplicate['node'], saved['node'])
        self.assertEqual((await self.request(query='测试资料'))['items'][0]['category'], 'inbox')
        self.devices.set_permission('one', 'knowledge_import', False)
        self.assertTrue((await self.request(op, **fields))['error'])

    async def test_task_overview(self):
        self.sessions.start('desktop', 'run', '整理资料' * 100, 'private-model', '/private')
        self.sessions.append_event('run', dict(type='started'))
        self.assertTrue((await self.request('tasks'))['error'])
        self.devices.set_permission('one', 'tasks', True)
        self.assertTrue((await self.request('tasks', key='two'))['error'])
        self.assertTrue((await self.request('tasks', run='run'))['error'])
        page = await self.request('tasks')
        self.assertEqual(page['active'][0]['status'], 'running')
        self.assertEqual(len(page['active'][0]['preview']), 200)
        self.assertEqual(page['recent'], [])
        self.assertNotIn('/private', str(page))
        self.assertNotIn('private-model', str(page))
        self.sessions.append_event('run', dict(type='response', content='private-output'))
        page = await self.request('tasks')
        self.assertEqual(page['active'], [])
        self.assertEqual(page['recent'][0]['status'], 'completed')
        self.assertNotIn('private-output', str(page))
        self.devices.set_permission('one', 'tasks', False)
        self.assertTrue((await self.request('tasks'))['error'])

    async def test_schedule_management_permission_and_execution(self):
        finished = asyncio.Event()

        async def execute(prompt, history, model, workdir, emit, run_id):
            self.assertEqual(prompt, '更新后的任务')
            emit(dict(type='response', content='private-result'))

        settings = SimpleNamespace(load=lambda: dict(model='test', api_key='test'))
        scheduler = self.catalog.scheduler = Scheduler(
            self.sessions, execute, lambda _: None, settings, self.workspace, {})
        self.addAsyncCleanup(scheduler.close)
        scheduler.on_result(lambda _: finished.set())
        await scheduler.start()

        async def request(action, **fields):
            return await self.request('schedules', action=action, **fields)

        payload = dict(prompt='定时任务' * 100, next_at=time.time() + 3600, interval_seconds=120.5)
        self.assertTrue((await request('create', **payload))['error'])
        self.devices.set_permission('one', 'tasks', True)
        self.assertTrue((await request('list', after=''))['error'])
        self.devices.set_permission('one', 'schedules', True)
        self.assertTrue((await request('create', **payload, model_id='injected'))['error'])
        self.assertEqual((await request('create', **dict(payload, next_at=0)))['status'],
                         'future_time_required')
        self.assertEqual((await request('create', **payload))['status'], 'ok')
        page = await request('list', after='')
        item, = page['items']
        job = item['id']
        self.assertEqual(len(item['prompt']), 160)
        self.assertNotIn('session_id', item)
        self.assertNotIn('model_id', item)
        detail = (await request('detail', job=job))['item']
        self.assertEqual(detail['prompt'], payload['prompt'])
        self.assertEqual((await request('list', after=job))['items'], [])
        self.assertTrue((await request('delete', key='two', job=job))['error'])
        self.assertEqual((await request('enable', job=job, enabled=False))['status'], 'ok')
        self.assertEqual((await request('update', job=job, **dict(payload, prompt='更新后的任务')))['status'], 'ok')
        self.assertEqual((await request('run', job=job))['status'], 'ok')
        self.assertEqual((await request('run', job=job))['status'], 'active')
        await asyncio.wait_for(finished.wait(), 2)
        detail = (await request('detail', job=job))['item']
        self.assertFalse(detail['enabled'])
        self.assertEqual(detail['next_at'], payload['next_at'])
        self.assertEqual(detail['last_result'], 'response')
        self.assertNotIn('private-result', str(detail))
        self.devices.set_permission('one', 'schedules', False)
        self.assertTrue((await request('delete', job=job))['error'])
        self.devices.set_permission('one', 'schedules', True)
        self.assertEqual((await request('delete', job=job))['status'], 'ok')
        self.assertEqual(scheduler.list(), [])

    @unittest.skipUnless(DIRECTORIES, 'requires descriptor-relative traversal')
    async def test_directory(self):
        self.devices.set_permission('one', 'directory', True)
        root = self.workspace
        for name in ('.keys', '项目'):
            (root / name).mkdir()
        (root / 'link').symlink_to(root.parent)
        for n in range(42):
            (root / '项目' / str(n)).write_text('abc')
        page = await self.request('directory')
        self.assertEqual([row['name'] for row in page['items']], ['项目'])
        first = await self.request('directory', parts=['项目'])
        last = await self.request('directory', parts=['项目'], after=first['after'])
        self.assertEqual(len(first['items']), 40)
        self.assertEqual(len(last['items']), 2)
        self.assertEqual(last['items'][0]['size'], 3)
        for name in ['.', '..', '/tmp', '项目/..', 'link', '.keys', 'Sessions', 'sessions']:
            self.assertTrue((await self.request('directory', parts=[name]))['error'])
