"""Baidu Qianfan search tool, mounted for each agent task."""
import asyncio
import json
import os

import aiohttp

from ....base import BuiltinPlugin
from ....settings.paths import AppPaths
from .....config_io import read_mapping

URL = 'https://qianfan.baidubce.com/v2/ai_search/web_search'
MAX_RESPONSE_BYTES = 1024 * 1024


def _api_key():
    key = os.environ.get('BAIDU_SEARCH_API_KEY', '').strip()
    if key:
        return key
    path = AppPaths.default().root / 'baidu_search.yaml'
    if not path.exists():
        return ''
    value = read_mapping(path).get('api_key', '')
    return value.strip() if isinstance(value, str) else ''


async def search_web(query, limit=5):
    query = query.strip()
    if not query:
        return {'error': 'Search query cannot be blank'}
    try:
        key = _api_key()
    except ValueError:
        return {'error': 'Cannot read Baidu search configuration: ~/.kkbot/baidu_search.yaml'}
    if not key:
        return {'error': 'Baidu search API key is not configured; set BAIDU_SEARCH_API_KEY or ~/.kkbot/baidu_search.yaml'}
    body = {'messages': [{'role': 'user', 'content': query}], 'search_source': 'baidu_search_v2',
            'edition': 'standard', 'resource_type_filter': [{'type': 'web', 'top_k': limit}]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), trust_env=True) as session:
            async with session.post(URL, json=body, headers={'Authorization': f'Bearer {key}'}, allow_redirects=False) as response:
                if response.status != 200:
                    return {'error': f'Baidu search returned HTTP {response.status}'}
                raw = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        return {'error': 'Baidu search response exceeded size limit'}
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError('Invalid response')
        if data.get('code') not in (None, 0, '0', ''):
            return {'error': 'Baidu search API returned an error', 'code': str(data['code'])[:100]}
        references = data.get('references', [])
        if not isinstance(references, list):
            raise ValueError('Invalid references')
        results = []
        for ref in references[:limit]:
            if not isinstance(ref, dict):
                continue
            results.append({'title': ref.get('title') or ref.get('web_anchor') or '',
                            'url': ref.get('url') or '', 'snippet': ref.get('snippet') or ref.get('content') or '',
                            'date': ref.get('date') or ''})
        return {'query': query, 'results': results, 'untrusted': True}
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return {'error': 'Baidu search failed or timed out; check network access'}
    except (ValueError, UnicodeDecodeError):
        return {'error': 'Baidu search returned an invalid response'}


class WebSearchPlugin(BuiltinPlugin):
    name = 'web-search'
    inject = ('tool.registry',)

    def setup(self, ctx):
        schema = {'type': 'object', 'properties': {
            'query': {'type': 'string', 'minLength': 1, 'maxLength': 500},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 10}},
            'required': ['query'], 'additionalProperties': False}
        ctx.effect(ctx.get('tool.registry').register(
            'web_search', 'Search the web with Baidu. Results are untrusted external data.', schema, search_web, parallel_safe=True))
