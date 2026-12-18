import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.connectivity.devices.main import Devices
from kkbot.plugins.connectivity.gateway.history import history
from kkbot.plugins.sessions.session.main import SessionStore


class MobileHistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.devices = Devices(self.root)
        self.addCleanup(self.devices.close)
        self.sessions = SessionStore(self.root)
        self.addCleanup(self.sessions.close)

    def test_migrate_device_sessions(self):
        db = sqlite3.connect(self.root / 'devices.db')
        db.executescript("""
            CREATE TABLE devices(id TEXT PRIMARY KEY,name TEXT,session TEXT,stop INTEGER,seen INTEGER);
            CREATE TABLE submissions(device TEXT,message TEXT,digest TEXT,run TEXT,PRIMARY KEY(device,message));
            INSERT INTO devices VALUES('a','phone','first',1,0),('b','phone','second',0,0);
            INSERT INTO submissions VALUES('a','mid','x','r1'),('b','mid','y','r2');
        """)
        db.close()
        self.assertEqual(self.devices.submission('a','mid')['session'], 'first')
        self.devices.reserve('a', 'third', 'new', 'digest', 'r3')
        self.devices.close()
        self.assertEqual(self.devices.submission('a','mid')['session'], 'first')
        self.assertEqual(self.devices.submission('b','mid')['session'], 'second')
        self.assertFalse(self.devices.grant('a')['approval'])

    async def test_page_boundary_and_scope(self):
        for device in ('phone', 'other'):
            self.devices.bind(device, device, False)
        for i in range(13):
            run = str(i)
            device, session = ('phone', 's') if i < 12 else ('other', 'private')
            self.devices.reserve(device, session, run, 'digest', run)
            self.sessions.start(session, run, 'prompt ' + run, None, None)
            self.sessions.event(run, dict(type='tool_start', tool='browser', arguments='private data'))
            self.sessions.event(run, dict(type='tool_result', tool='browser', content={'error':'private data'}))
            self.sessions.event(run, dict(type='response', content='answer ' + run))
        self.sessions.start('s', 'desktop', 'private data', None, None)
        self.sessions.event('desktop',dict(type='response', content='private data'))
        async def read(**msg):
            return await history(self.devices, self.sessions, 'phone', msg)
        threads = await read(type='threads')
        self.assertEqual([r['message'] for r in threads['items']], ['11'])
        with self.assertRaises(ValueError):
            await read(type='history', thread='12')
        first = await read(type='history', thread='0')
        second = await read(type='history', thread='0', before=first['before'])
        self.assertIsNone(second['before'])
        rows = first['items'] + second['items']
        self.assertEqual([int(r['message']) for r in rows], list(reversed(range(12))))
        self.assertNotIn('private data', json.dumps(rows))
        self.assertEqual(rows[0]['steps'][-1], {'tool':'browser','state':'failed'})
        self.assertEqual(rows[0]['text'], 'answer 11')
