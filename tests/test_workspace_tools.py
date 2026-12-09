import json
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.tools.workspace.main import _edit, _list, _write


class WorkspaceToolTests(unittest.IsolatedAsyncioTestCase):
    def test_file_operations_and_boundaries(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            (root / 'folder').mkdir()
            (root / 'link').symlink_to(outside, target_is_directory=True)
            _write(root, 'folder/example.md', 'hello world')
            self.assertEqual(_list(root, 'folder', 10)['entries'][0]['name'], 'example.md')
            _edit(root, 'folder/example.md', 'world', 'kkbot')
            self.assertEqual((root / 'folder/example.md').read_text(), 'hello kkbot')
            with self.assertRaises(FileExistsError):
                _write(root, 'folder/example.md', 'overwrite')
            with self.assertRaises(ValueError):
                _edit(root, 'folder/example.md', 'missing', 'x')
            for path in ('../outside', 'sessions/log', '/tmp/outside', 'link/test'):
                with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                    _write(root, path, 'x')

    async def test_tools_are_available_and_traced_in_agent_loop(self):
        class Model:
            def __init__(self): self.calls = 0
            async def complete(self, messages, tools):
                names = {tool['function']['name'] for tool in tools}
                assert {'read_file', 'list_dir', 'write_file', 'edit_file'} <= names
                self.calls += 1
                if self.calls == 1:
                    return {'role': 'assistant', 'content': None, 'tool_calls': [{'id': '1', 'type': 'function', 'function': {'name': 'write_file', 'arguments': json.dumps({'path': 'note.md', 'content': 'hello'})}}]}
                return {'role': 'assistant', 'content': 'done'}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events = []
            result = await run_agent('create a file', Model(), Config(workdir=root, data_dir=root), observe=events.append)
            self.assertEqual(result['status'], 'completed')
            self.assertEqual((root / 'note.md').read_text(), 'hello')
            self.assertTrue(any(event.get('type') == 'tool_result' and event.get('tool') == 'write_file' for event in events))
