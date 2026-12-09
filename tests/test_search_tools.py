import json
import shutil
import tempfile
import unittest
from pathlib import Path
from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.tools.search.main import _rg


class SearchTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(shutil.which('rg'), 'ripgrep unavailable')
    async def test_search_scope_and_agent_events(self):
        class Model:
            def __init__(self): self.count = 0
            async def complete(self, messages, tools):
                self.count += 1
                names = {t['function']['name'] for t in tools}
                assert {'grep', 'find_files', 'web_search'} <= names
                assert 'baidu_search' not in names
                if self.count == 1:
                    return {'role': 'assistant', 'tool_calls': [{'id': '1', 'type': 'function', 'function': {'name': 'grep', 'arguments': json.dumps({'pattern': 'needle'})}}]}
                return {'role': 'assistant', 'content': 'done'}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'note.md').write_text('needle here')
            (root / 'sessions').mkdir()
            (root / 'sessions' / 'private.md').write_text('needle private')
            events = []
            result = await run_agent('search', Model(), Config(workdir=root, data_dir=root), observe=events.append)
            tool_message = next(json.loads(item['content']) for item in result['messages'] if item['role'] == 'tool')
            self.assertIn('note.md:1:needle here', tool_message['output'])
            self.assertNotIn('private', tool_message['output'])
            self.assertTrue(any(e.get('type') == 'tool_result' and e.get('tool') == 'grep' for e in events))
            files = await _rg(root, ['--files'], '*.md')
            self.assertIn('note.md', files['output'])
            self.assertNotIn('private.md', files['output'])
