from tests.model_helpers import configure_model
import json
import io
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from email.message import Message
from types import SimpleNamespace
from unittest.mock import patch

from kkbot.plugins.server import http as web
from kkbot.plugins.settings.store import SettingsStore
from kkbot.plugins.settings.paths import AppPaths, initialize


class FakeModel:
    async def complete(self, messages, tools):
        return {'role':'assistant', 'content':'联调成功'}


class WebTests(unittest.TestCase):
    def test_browser_plugin_asset_paths(self):
        for url in ('/theme.css', '/sidebar.css', '/conversation.css', '/main.js', '/core/runtime.js',
                    '/plugins/chat/main.js', '/plugins/flow/main.js'):
            self.assertIsNotNone(web.asset_file(url), url)
        for url, mime in (('/assets/icons.svg', 'image/svg+xml'), ('/assets/kkbot-mark.png', 'image/png'),
                          ('/plugins/settings/devices/style.css', 'text/css')):
            path, content_type = web.asset_file(url)
            self.assertTrue(path.is_file(), url)
            self.assertEqual(content_type, mime)
        for url in ('/plugins/../../kkbot/cordis.py', '/plugins/../../README.md', '/package.json', '/plugins/chat/config.yaml'):
            self.assertIsNone(web.asset_file(url), url)

    def test_streaming_handler_with_injected_services(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / 'settings.json')
            configure_model(store, {'provider': 'openai', 'model': 'test',
                        'base_url': 'https://example.com/v1', 'api_key': 'secret'})
            handler = web.Handler.__new__(web.Handler)
            handler.store = store
            handler.model_factory = lambda _: FakeModel()
            paths = initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')
            handler.paths = paths
            seen_configs = []
            async def run(prompt, model, config, **kwargs):
                seen_configs.append(config)
                return await web.run_agent(prompt, model, config, **kwargs)
            handler.agent_run = run
            handler.server = SimpleNamespace(server_port=9876)
            handler.headers = Message()
            handler.headers['Host'] = '127.0.0.1:9876'
            handler.headers['Content-Type'] = 'application/json'
            body = json.dumps({'prompt': 'hi', 'history': []}).encode()
            handler.headers['Content-Length'] = str(len(body))
            handler.path = '/api/run'
            handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
            with patch.object(handler, 'send_response') as response, \
                    patch.object(handler, 'send_header'), patch.object(handler, 'end_headers'):
                handler.do_POST()
            response.assert_called_once_with(200)
            events = [json.loads(line) for line in handler.wfile.getvalue().splitlines()]
            self.assertTrue(any(event.get('node') == 'llm' for event in events))
            self.assertEqual(events[-1], {'type': 'response', 'content': '联调成功'})
            self.assertEqual(seen_configs[0].data_dir, paths.data)
            self.assertEqual(seen_configs[0].workdir, paths.workspace)

    def test_settings_and_streaming_run(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(web.Handler, 'paths', initialize(AppPaths(Path(directory) / '.kkbot'), legacy_data=Path(directory) / 'missing')), patch.object(web.Handler, 'store', SettingsStore(Path(directory) / 'settings.json')), patch.object(web.Handler, 'model_factory', staticmethod(lambda _: FakeModel())):
            with ThreadingHTTPServer(('127.0.0.1', 0), web.Handler) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f'http://127.0.0.1:{server.server_port}'
                def post(path, obj):
                    req = urllib.request.Request(base + path, data=json.dumps(obj).encode(), headers={'Content-Type':'application/json'})
                    return urllib.request.urlopen(req)
                try:
                    configure_model(web.Handler.store, {'provider':'openai', 'model':'test', 'base_url':'https://example.com/v1', 'api_key':'secret'})
                    with post('/api/run', {'prompt':'hi', 'history':[]}) as response:
                        events = [json.loads(line) for line in response]
                    self.assertTrue(any(event.get('node') == 'llm' for event in events))
                    self.assertEqual(events[-1], {'type':'response', 'content':'联调成功'})
                    with urllib.request.urlopen(base + '/') as response:
                        self.assertIn(b'kkbot', response.read())
                finally:
                    server.shutdown()
                    thread.join()
