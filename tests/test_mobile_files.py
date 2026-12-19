import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from kkbot.plugins.artifacts.main import WorkspaceArtifacts, file_version
from kkbot.plugins.connectivity.devices.main import Devices
from kkbot.plugins.connectivity.gateway.files import LIMIT, Transfers


class MobileFilesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.devices = Devices(self.root)
        self.addCleanup(self.devices.close)
        self.devices.bind('phone', 'phone', False)
        self.devices.bind('second', 'second', False)
        self.devices.reserve('phone', 's', 'message', 'digest', 'run')
        self.devices.reserve('second', 'x', 'private', 'digest', 'other')
        access = SimpleNamespace(sessions=self, resolve_workspace=lambda _: self.root)
        self.files = Transfers(self.devices, 'phone', access, WorkspaceArtifacts(self.root))

    async def run_summaries(self, pairs, details):
        self.assertEqual(pairs, [('s', 'run')])
        return {'run': dict(events=[dict(type='response', text='[结果](<结果 1.md>) [外部](https://example.com)')])}

    def workspace_files(self, session, run):
        return str(self.root), self.records

    async def request(self, op, **fields):
        return await self.files.request(dict(id='1'*32, op=op, **fields))

    async def test_permission_scope_and_version(self):
        self.assertTrue((await self.request('list', message='message'))['error'])
        self.devices.set_permission('phone', 'files', True)
        self.assertTrue((await self.request('list', message='private'))['error'])
        self.records = {}
        for name in ('结果 1.md', 'other.txt'):
            path = self.root / name
            path.write_bytes(b'abc')
            self.records[name] = dict(path=name, size=3, version=file_version(path.stat()))
        items = (await self.request('list', message='message'))['items']
        self.assertEqual([x['name'] for x in items], ['结果 1.md'])
        info = dict(message='message', file=items[0]['file'])
        self.assertTrue((await self.request('open', message='message', file='../other.txt'))['error'])
        self.assertEqual((await self.request('open', **info))['size'], 3)
        self.devices.set_permission('phone', 'files', False)
        self.assertTrue((await self.request('get', offset=0))['error'])
        self.devices.set_permission('phone', 'files', True)
        (self.root / '结果 1.md').write_bytes(b'changed')
        self.assertTrue((await self.request('open', **info))['error'])

        changed = (await self.request('list', message='message'))['items'][0]
        self.assertEqual(changed['status'], 'changed')
        self.assertNotIn('parts', changed)
        self.devices.set_permission('phone', 'directory', True)
        self.assertTrue((await self.request('workspace', parts=['结果 1.md'], revision='old'))['error'])
        self.devices.set_permission('phone', 'workspace_read', True)
        latest = (await self.request('list', message='message'))['items'][0]
        params = dict(parts=latest['parts'], revision=latest['revision'])
        self.assertEqual((await self.request('workspace', **params))['size'], 7)
        self.assertEqual(base64.b64decode((await self.request('get', offset=0))['data']), b'changed')
        self.devices.set_permission('phone', 'workspace_read', False)
        self.assertTrue((await self.request('get', offset=0))['error'])
        self.assertTrue((await self.request('workspace', **params))['error'])
        self.devices.set_permission('phone', 'workspace_read', True)
        (self.root / '结果 1.md').write_bytes(b'updated')
        self.assertEqual((await self.request('workspace', **params))['reason'], 'changed')
        (self.root / '结果 1.md').unlink()
        self.assertEqual((await self.request('list', message='message'))['items'][0]['status'], 'missing')

    async def test_workspace_boundaries(self):
        from kkbot.plugins.connectivity.catalog import version_token
        for field in ('files', 'directory', 'workspace_read'):
            self.devices.set_permission('phone', field, True)
        (self.root / 'link').symlink_to(self.root)
        for name in ['.private', 'sessions/log', 'uploads/file', 'safe/file']:
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'secret')
            if name == 'safe/file':
                (self.root / 'alias').symlink_to(path)
                paths = [['alias'], ['link', 'safe', 'file'], ['safe/file'], ['..', self.root.name, 'safe', 'file']]
            else:
                paths = [name.split('/')]
            for parts in paths:
                result = await self.request('workspace', parts=parts, revision=version_token(file_version(path.stat())))
                self.assertTrue(result['error'])

    async def test_upload_integrity_and_reconnect(self):
        self.devices.set_permission('phone', 'files', True)
        for name, size in (('../file', 1), ('a/b', 1), ('ok', LIMIT+1), ('a\nb', 2)):
            self.assertTrue((await self.request('begin', name=name, size=size))['error'])
        part = base64.b64encode(b'abc').decode()
        await self.request('begin', name='a.txt', size=3)
        self.assertTrue((await self.request('put', data=part, offset=1))['error'])
        await self.request('begin', name='a.txt', size=3)
        await self.request('put', data=part, offset=0)
        with self.assertRaises(ValueError):
            await self.files.consume('0'*64)
        self.assertFalse((self.root / 'uploads').exists())
        await self.request('begin', name='a.txt', size=3)
        await self.request('put', data=part, offset=0)
        new = Transfers(self.devices, 'phone', self.files.access, self.files.artifacts)
        with self.assertRaises(ValueError):
            await new.consume(hashlib.sha256(b'abc').hexdigest())
        self.devices.revoke('phone')
        with self.assertRaises(ValueError):
            await self.files.consume(hashlib.sha256(b'abc').hexdigest())
