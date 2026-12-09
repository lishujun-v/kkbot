import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import WSMsgType, WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore
from kkbot.plugins.workbench.files import DOCUMENT_LIMIT, MEDIA_LIMIT
from kkbot.plugins.workbench.main import Workbench


class WorkbenchPreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.service = Workbench(self.root, lambda _: self.root)

    async def preview(self, path, options=''):
        request = make_mocked_request('GET', f'/api/workbench/preview?path={path}{options}')
        return await self.service.preview(request)

    async def test_html_assets_are_embedded_without_serving_active_html(self):
        (self.root / 'docs').mkdir()
        source = ('<!doctype html>\n<html lang="zh"><link rel="stylesheet" href="theme.css">'
                  '<img src="../logo.svg" alt="Logo"><img src="../alias.svg"><img src="../.secret.svg">'
                  '<link rel="stylesheet" href="https://example.com/theme.css"><img src="../../outside.svg">'
                  '<div class="hero">你好</div></html>')
        (self.root / 'docs/index.html').write_text(source, encoding='utf-8')
        (self.root / 'docs/theme.css').write_text('.hero { color: blue; }', encoding='utf-8')
        (self.root / 'logo.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding='utf-8')
        (self.root / '.secret.svg').write_text('private', encoding='utf-8')
        (self.root / 'alias.svg').symlink_to(self.root / 'logo.svg')
        raw = await self.preview('docs/index.html')
        self.assertEqual(raw.content_type, 'text/plain')
        self.assertEqual(raw.text, source)
        rendered = await self.preview('docs/index.html', '&assets=1')
        self.assertEqual(rendered.content_type, 'application/json')
        self.assertIn('sandbox', rendered.headers['Content-Security-Policy'])
        document = json.loads(rendered.body)
        self.assertEqual(document['source'], source)
        html = document['html']
        self.assertIn('data:text/css;charset=utf-8;base64,', html)
        self.assertEqual(html.count('data:image/svg+xml;base64,'), 1)
        self.assertIn('<html lang="zh">', html)
        self.assertIn('https://example.com/theme.css', html)
        self.assertIn('src="../../outside.svg"', html)
        self.assertIn('src="../.secret.svg"', html)
        self.assertIn('src="../alias.svg"', html)

    async def test_binary_mime_validation_and_per_format_limits(self):
        for name, data, mime in (
            ('report.PDF', b'%PDF-1.7\0trial', 'application/pdf'),
            ('demo.webm', b'\0video', 'video/webm'),
            ('sample.wav', b'RIFF\0', 'audio/wav'),
            ('logo.svg', b'<svg/>', 'image/svg+xml'),
        ):
            (self.root / name).write_bytes(data)
            response = await self.preview(name)
            self.assertEqual(response.content_type, mime)
            self.assertEqual(response.body, data)
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        (self.root / 'fake.pdf').write_text('<html><script>test()</script></html>')
        with self.assertRaises(web.HTTPUnsupportedMediaType):
            await self.preview('fake.pdf')
        for name, limit in [('large.pdf', DOCUMENT_LIMIT), ('large.mp4', MEDIA_LIMIT), ('large.txt', 2 * 1024 * 1024)]:
            with (self.root / name).open('wb') as file:
                file.truncate(limit + 1)
            with self.assertRaises(web.HTTPRequestEntityTooLarge) as error:
                await self.preview(name)
            self.assertIn(f'{limit // (1024 * 1024)} MB', error.exception.text)

    async def test_presentation_previews_use_converter_and_report_unavailable_dependency(self):
        with patch('kkbot.plugins.workbench.files.presentation_pdf', return_value=b'%PDF-1.7') as convert:
            for name, suffix in [('deck.PPT', '.ppt'), ('deck.pptx', '.pptx')]:
                (self.root / name).write_bytes(b'presentation')
                response = await self.preview(name)
                self.assertEqual((response.content_type, response.body), ('application/pdf', b'%PDF-1.7'))
                convert.assert_called_with(b'presentation', suffix)
        (self.root / 'deck.pptx').write_bytes(b'PK\x03\x04test')
        with (patch('kkbot.plugins.artifacts.presentation_preview.shutil.which', return_value=None),
              patch('kkbot.plugins.artifacts.presentation_preview.Path.is_file', return_value=False)):
            response = await self.preview('deck.pptx')
            self.assertEqual(response.status, 503)
            self.assertIn('LibreOffice', response.text)
        (self.root / 'deck.pptx').write_text('not a PowerPoint document')
        self.assertEqual((await self.preview('deck.pptx')).status, 415)


class WorkbenchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        paths = initialize(AppPaths(self.root / '.kkbot'), legacy_data=self.root / 'missing')
        self.workspace = paths.workspace
        app = create_app(store=SettingsStore(paths.settings), model_factory=None, agent_run=None, paths=paths)
        self.client = TestClient(TestServer(app, host='127.0.0.1'))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.origin = str(self.client.make_url('/')).rstrip('/')

    async def test_task_board_page_is_served(self):
        response = await self.client.get('/plugins/task-board/board.html')
        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, 'text/html')
        page = await response.text()
        self.assertIn('全部任务', page)
        self.assertIn('/api/workbench/task-board', page)

    async def test_task_board_http_and_conflict(self):
        response = await self.client.get('/api/workbench/task-board')
        self.assertEqual(response.status, 200)
        first = await response.json()
        current_day = next(iter(first['state']['days'].values()))
        current_day['tasks'].append({'id': 'one', 'title': '测试', 'status': 'todo'})
        response = await self.client.put('/api/workbench/task-board', json=first)
        self.assertEqual(response.status, 200)
        response = await self.client.put('/api/workbench/task-board', json=first)
        self.assertEqual(response.status, 409)
        response = await self.client.get('/api/workbench/task-board', headers={'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(response.status, 403)
        response = await self.client.get('/api/workbench/task-board')
        self.assertEqual(next(iter((await response.json())['state']['days'].values()))['tasks'][0]['title'], '测试')

    async def test_preview_is_read_only_and_rooted(self):
        project = self.root / 'project'
        project.mkdir()
        (project / 'docs').mkdir()
        (project / 'docs' / '说明.md').write_text('# hello', encoding='utf-8')
        (project / '.secret').write_text('secret')
        (project / 'private').symlink_to(self.workspace, target_is_directory=True)
        os.link(project / '.secret', project / 'hardlink')
        (self.workspace / 'uploads').mkdir(exist_ok=True)
        response = await self.client.post('/api/projects', json={'path': str(project)})
        self.assertEqual(response.status, 201)
        response = await self.client.get('/api/workbench/files', params={'workdir': str(project)})
        self.assertEqual((await response.json())['entries'], [{'name': 'docs', 'type': 'directory'}])
        response = await self.client.get('/api/workbench/files')
        self.assertNotIn('uploads', [item['name'] for item in (await response.json())['entries']])
        response = await self.client.get('/api/workbench/preview',
                                         params={'workdir': str(project), 'path': 'docs/说明.md'})
        self.assertEqual(response.content_type, 'text/plain')
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(await response.text(), '# hello')
        for path in ('/docs/说明.md', '../outside.txt', '.secret', 'hardlink', 'private/file'):
            response = await self.client.get('/api/workbench/preview',
                                             params={'workdir': str(project), 'path': path})
            self.assertEqual(response.status, 404, path)
        response = await self.client.get('/api/workbench/files', params={'workdir': str(self.root)})
        self.assertEqual(response.status, 400)
        response = await self.client.get('/api/workbench/files', headers={'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(response.status, 403)

    @unittest.skipUnless(os.name == 'posix' and Path('/bin/bash').exists(), 'PTY and Bash required')
    async def test_terminal_origin_pty_resize_and_disconnect(self):
        url = '/api/workbench/terminal'
        for headers in ({}, {'Origin': 'https://example.com'}):
            with self.assertRaises(WSServerHandshakeError) as caught:
                await self.client.ws_connect(url, headers=headers)
            self.assertEqual(caught.exception.status, 403)

        async with self.client.ws_connect(url, headers={'Origin': self.origin}) as ws:
            self.assertEqual((await ws.receive_json(timeout=5))['type'], 'ready')

            async def output_until(marker):
                output = b''
                while marker not in output:
                    message = await ws.receive(timeout=5)
                    self.assertEqual(message.type, WSMsgType.BINARY, message)
                    output += message.data
                    await ws.send_json({'type': 'ack'})
                return output

            await ws.send_json({'type': 'resize', 'cols': 90, 'rows': 23})
            await ws.send_json({'type': 'input', 'data': "pwd; stty size; printf '%%DONE%%\\n'\n"})
            output = await output_until(b'%DONE%\r\n')
            self.assertIn(os.fsencode(self.workspace), output)
            self.assertIn(b'23 90', output)
            await ws.send_json({'type': 'input', 'data': "printf '%%SHELL:%s%%\\n' \"$$\"\n"})
            output = await output_until(b'%\r\n')
            pid = int(output.split(b'%SHELL:')[-1].split(b'%')[0])
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            await asyncio.sleep(.05)
        else:
            self.fail('terminal shell was not reaped on disconnect')
