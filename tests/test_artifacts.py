import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.artifacts.diff import diff_lines
from kkbot.plugins.artifacts.main import WorkspaceArtifacts
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore
from tests.model_helpers import configure_model

PIXEL_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jQZsAAAAASUVORK5CYII=')


class ArtifactTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_files_are_persisted_and_preview_is_bound_to_recorded_path_and_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = initialize(AppPaths(root / '.kkbot'), legacy_data=root / 'missing')
            workspace = paths.workspace
            (workspace / 'old.txt').write_text('remove me')
            (workspace / 'edit.txt').write_text('original')
            (workspace / 'keep.txt').write_text('unrelated')
            (root / 'outside.txt').write_text('outside')
            settings = SettingsStore(paths.settings)
            configure_model(settings, {'provider': 'openai', 'model': 'test',
                                       'base_url': 'https://example.com', 'api_key': 'secret'})

            async def agent(prompt, model, config, *, observe, history):
                (config.workdir / 'old.txt').unlink()
                (config.workdir / 'edit.txt').write_text('changed')
                (config.workdir / '结果.txt').write_text('运行结果')
                (config.workdir / 'pixel.png').write_bytes(PIXEL_PNG)
                (config.workdir / '.private').write_text('skip')
                (config.workdir / 'link.txt').unlink(missing_ok=True)
                (config.workdir / 'link.txt').symlink_to(root / 'outside.txt')
                if prompt == 'cancel':
                    observe({'type': 'tool_start', 'tool': 'bash'})
                    await asyncio.Event().wait()
                return {'status': 'completed', 'final_answer': 'done'}

            app = create_app(store=settings, model_factory=lambda _: object(), agent_run=agent, paths=paths)
            async with TestClient(TestServer(app, host='127.0.0.1')) as client:
                async with client.ws_connect('/api/ws') as ws:
                    await ws.send_json({'type': 'run', 'run_id': 'completed', 'session_id': 'chat',
                                        'prompt': 'create', 'task_mode': 'code'})
                    self.assertEqual((await ws.receive_json(timeout=2))['type'], 'started')
                    event = await ws.receive_json(timeout=2)
                    self.assertEqual(event['type'], 'workspace_files')
                    self.assertEqual({file['path']: file['change'] for file in event['files']},
                                     {'edit.txt': 'modified', 'old.txt': 'deleted', '结果.txt': 'added', 'pixel.png': 'added'})
                    self.assertTrue(event['diffs'])
                    files = {file['path']: file for file in event['files']}
                    self.assertIn('-original', files['edit.txt']['diff'])
                    self.assertIn('+changed', files['edit.txt']['diff'])
                    self.assertIn('-remove me', files['old.txt']['diff'])
                    self.assertIn('+运行结果', files['结果.txt']['diff'])
                    self.assertEqual(files['pixel.png']['diff_status'], 'unavailable')
                    self.assertEqual(files['pixel.png']['diff_reason'], 'format')
                    self.assertEqual((await ws.receive_json(timeout=2))['type'], 'response')

                response = await client.get('/api/sessions/chat')
                run = (await response.json())['runs'][0]
                self.assertEqual(run['events'][-2]['files'], event['files'])

                route = '/api/sessions/chat/runs/completed/file'
                response = await client.get(route, params={'path': '结果.txt', 'preview': '1'})
                self.assertEqual(response.content_type, 'text/plain')
                self.assertEqual(await response.text(), '运行结果')
                response = await client.get(route, params={'path': '结果.txt'})
                self.assertEqual(response.headers['Content-Disposition'], "attachment; filename*=UTF-8''%E7%BB%93%E6%9E%9C.txt")
                self.assertEqual(await response.read(), '运行结果'.encode('utf-8'))
                response = await client.get(route, params={'path': 'pixel.png', 'preview': '1'})
                self.assertEqual(response.content_type, 'image/png')
                self.assertEqual(await response.read(), PIXEL_PNG)

                for path in ('../outside.txt', '.private', 'old.txt', 'keep.txt', 'link.txt'):
                    response = await client.get(route, params={'path': path})
                    self.assertEqual(response.status, 404, path)
                response = await client.get(route.replace('/chat/', '/other/'), params={'path': '结果.txt'})
                self.assertEqual(response.status, 404)

                (workspace / '结果.txt').unlink()
                (workspace / '结果.txt').symlink_to(root / 'outside.txt')
                response = await client.get(route, params={'path': '结果.txt'})
                self.assertEqual(response.status, 404)
                (workspace / '结果.txt').unlink()
                (workspace / '结果.txt').write_text('new version')
                response = await client.get(route, params={'path': '结果.txt'})
                self.assertEqual(response.status, 404)

                (workspace / 'old.txt').write_text('ready')
                async with client.ws_connect('/api/ws') as ws:
                    await ws.send_json({'type': 'run', 'run_id': 'stopped', 'session_id': 'chat',
                                        'prompt': 'cancel'})
                    self.assertEqual((await ws.receive_json(timeout=2))['type'], 'started')
                    self.assertEqual((await ws.receive_json(timeout=2))['type'], 'tool_start')
                    await ws.send_json({'type': 'cancel', 'run_id': 'stopped'})
                    event = await ws.receive_json(timeout=2)
                    self.assertEqual(event['type'], 'workspace_files')
                    self.assertNotIn('diffs', event)
                    self.assertTrue(all('diff' not in file for file in event['files']))
                    self.assertEqual((await ws.receive_json(timeout=2))['type'], 'cancelled')


class DiffTests(unittest.TestCase):
    def test_diff_preserves_newline_change_and_bounds_output(self):
        patch, _ = diff_lines('one\n', 'one', 1024)
        self.assertEqual(patch['diff'], ['@@ -1 +1 @@', '-one', '+one', r'\ No newline at end of file'])
        patch, size = diff_lines('', 'line\n' * 500, 100)
        self.assertEqual(patch['diff_status'], 'truncated')
        self.assertLessEqual(size, 100)
        self.assertEqual(diff_lines('', 'line\n' * 1501, 1024)[0]['diff_status'], 'unavailable')

    def test_baseline_budget_prioritizes_small_source_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            artifacts = WorkspaceArtifacts(root)
            (root / 'big.txt').write_text('large file\n' * 8)
            (root / 'source.py').write_text('value = 1\n')
            with patch('kkbot.plugins.artifacts.main.MAX_SNAPSHOT_BYTES', 95):
                before, texts = artifacts._baseline(root, True)
            (root / 'big.txt').write_text('updated large file')
            (root / 'source.py').write_text('value = 2\n')
            changes, incomplete = artifacts._changes(root, before, texts)
        self.assertFalse(incomplete)
        big, source = changes
        self.assertEqual(big['diff_reason'], 'baseline_budget')
        self.assertEqual(source['diff'], ['@@ -1 +1 @@', '-value = 1', '+value = 2'])
