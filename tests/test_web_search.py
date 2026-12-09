import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.tools.web_search.main import search_web


class Content:
    def __init__(self, payload):
        self.payload = payload

    async def iter_chunked(self, size):
        yield self.payload


class Response:
    status = 200

    def __init__(self, payload):
        self.content = Content(payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


class WebSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_calls_baidu_as_web_search(self):
        class Model:
            async def complete(self, messages, tools):
                names = {tool['function']['name'] for tool in tools}
                assert 'web_search' in names and 'baidu_search' not in names
                if messages[-1]['role'] == 'tool':
                    return {'role': 'assistant', 'content': '找到搜索结果'}
                return {'role': 'assistant', 'tool_calls': [{
                    'id': 'search', 'type': 'function',
                    'function': {'name': 'web_search', 'arguments': '{"query":"天气"}'},
                }]}

        response = Response(b'{"references":[{"title":"Example","url":"https://example.com"}]}')
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {'BAIDU_SEARCH_API_KEY': 'test-key'}), \
                patch('aiohttp.ClientSession.post', return_value=response) as post:
            root = Path(directory)
            result = await run_agent('搜索天气', Model(), Config(workdir=root, data_dir=root))
        self.assertEqual(post.call_args.args[0], 'https://qianfan.baidubce.com/v2/ai_search/web_search')
        tool = next(message for message in result['messages'] if message['role'] == 'tool')
        self.assertEqual(json.loads(tool['content'])['results'][0]['url'], 'https://example.com')

    async def test_request_and_results(self):
        payload = json.dumps({'references': [{'title': 'Example', 'url': 'https://example.com', 'content': 'Summary'}]}).encode()
        with patch.dict(os.environ, {'BAIDU_SEARCH_API_KEY': 'test-key'}), patch('aiohttp.ClientSession.post', return_value=Response(payload)) as post:
            result = await search_web('天气', 3)
        self.assertEqual(result['results'][0]['snippet'], 'Summary')
        self.assertTrue(result['untrusted'])
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer test-key')
        self.assertEqual(post.call_args.kwargs['json']['resource_type_filter'], [{'type': 'web', 'top_k': 3}])
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    async def test_provider_error_and_malformed_response(self):
        with patch.dict(os.environ, {'BAIDU_SEARCH_API_KEY': 'test-key'}), patch('aiohttp.ClientSession.post', return_value=Response(b'{"code":"InvalidArgument"}')):
            self.assertEqual((await search_web('test'))['code'], 'InvalidArgument')
        with patch.dict(os.environ, {'BAIDU_SEARCH_API_KEY': 'test-key'}), patch('aiohttp.ClientSession.post', return_value=Response(b'not json')):
            self.assertIn('error', await search_web('test'))

    async def test_missing_key(self):
        with patch('kkbot.plugins.tools.web_search.main._api_key', return_value=''):
            self.assertIn('not configured', (await search_web('test'))['error'])
