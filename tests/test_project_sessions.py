import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.session.main import SessionStore


class ProjectSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SessionStore(self.temp.name)
        self.addCleanup(self.store.close)
        self.project = self.store.add_project(self.temp.name)

    def test_reuses_unused_session_and_creates_after_message(self):
        first = self.store.create_session(self.project['id'])
        self.assertEqual(first['id'], self.store.create_session(self.project['id'])['id'])
        self.store.start(first['id'], 'run-1', 'hello', None, self.temp.name)
        second = self.store.create_session(self.project['id'])
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(second['id'], self.store.create_session(self.project['id'])['id'])

    def test_renamed_session_is_not_reused_even_with_default_title(self):
        first = self.store.create_session(self.project['id'])
        self.store.rename(first['id'], '新会话')
        self.assertNotEqual(first['id'], self.store.create_session(self.project['id'])['id'])

    def test_empty_sessions_are_scoped_to_project(self):
        other_path = Path(self.temp.name) / 'other'
        other_path.mkdir()
        other = self.store.add_project(str(other_path))
        self.assertNotEqual(self.store.create_session(self.project['id'])['id'],
                            self.store.create_session(other['id'])['id'])
