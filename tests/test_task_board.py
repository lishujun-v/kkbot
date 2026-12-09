import datetime as dt
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.workbench.task_board.main import TaskBoard


class TaskBoardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.board = TaskBoard(Path(self.temp.name))

    def test_rollover_keeps_unfinished_and_history(self):
        first = self.board.read(dt.date(2026, 12, 1))
        day = first['state']['days']['2026-12-01']
        day['tasks'] = [{'id': 'a', 'title': '待办', 'status': 'doing', 'progress': '进展'},
                        {'id': 'b', 'title': '完成', 'status': 'done', 'progress': ''}]
        day['summary']['risk'] = '风险'
        self.board.save(first['state'], first['revision'])
        later = self.board.read(dt.date(2026, 12, 3))['state']['days']
        self.assertEqual(later['2026-12-01']['summary']['risk'], '风险')
        self.assertEqual(len(later['2026-12-03']['tasks']), 1)
        self.assertEqual(later['2026-12-03']['tasks'][0]['progress'], '')
        self.assertNotEqual(later['2026-12-03']['tasks'][0]['id'], 'a')
        self.assertEqual(later['2026-12-03']['copiedFrom'], '2026-12-01')

    def test_revision_survives_restart_and_rejects_stale_writes(self):
        first = self.board.read(dt.date(2026, 12, 1))
        stale = self.board.read(dt.date(2026, 12, 1))
        first['state']['days']['2026-12-01']['summary']['plan'] = '计划'
        self.board.save(first['state'], first['revision'])
        restarted = TaskBoard(Path(self.temp.name))
        with self.assertRaises(RuntimeError):
            restarted.save(stale['state'], stale['revision'])
        self.assertEqual(restarted._read()['days']['2026-12-01']['summary']['plan'], '计划')
