"""Web settings for HTTP JSON services used outside the chat model pipeline."""
import asyncio
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from uuid import uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from yarl import URL

from ...base import BuiltinPlugin

AUXILIARY_MODELS = 'web.auxiliary-models'
MAX_TEST_BYTES = 64 * 1024


class AuxiliaryModels:
    def __init__(self, path):
        self.path = path

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}

    @contextmanager
    def _transaction(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield self._read()
        finally:
            os.close(fd)

    def _write(self, services):
        fd, path = tempfile.mkstemp(prefix='.aux-models-', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(services, stream, ensure_ascii=False, indent=2, allow_nan=False)
            os.replace(path, self.path)
        finally:
            if os.path.exists(path):
                os.unlink(path)

    @staticmethod
    def _public(service):
        return {key: value for key, value in service.items() if key != 'token'} | {
            'has_token': bool(service['token']),
        }

    def list(self):
        return [self._public(service) for service in self._read().values()]

    @staticmethod
    def _prepare(payload, services):
        if not isinstance(payload, dict):
            raise ValueError('服务配置必须是 JSON 对象')
        name = payload.get('name', '').strip()
        if not name or len(name) > 80:
            raise ValueError('请输入 1–80 字符的服务名称')
        endpoint = URL(payload.get('endpoint', '').strip())
        if endpoint.scheme not in ('http', 'https') or not endpoint.host or endpoint.raw_user is not None or endpoint.fragment:
            raise ValueError('请输入有效的 HTTP 或 HTTPS 请求地址')
        if payload.get('protocol') != 'http-json':
            raise ValueError('请选择 HTTP JSON 调用方式')
        auth = payload.get('auth')
        if auth not in ('none', 'bearer'):
            raise ValueError('请选择认证方式')
        ident = payload.get('id')
        previous = services[ident] if ident is not None else None
        token = payload.get('token', '').strip() if auth == 'bearer' else ''
        if auth == 'bearer' and not token:
            if not previous or not previous['token'] or URL(previous['endpoint']).origin() != endpoint.origin():
                raise ValueError('请为此服务地址输入 Bearer token')
            token = previous['token']
        if len(token) > 4096 or any(ord(char) < 33 or ord(char) > 126 for char in token):
            raise ValueError('Bearer token 必须为不含空格的可打印 ASCII 字符')
        sample, schema = payload.get('input'), payload.get('output_schema')
        if not isinstance(sample, dict) or not isinstance(schema, dict):
            raise ValueError('输入样例与输出 Schema 都必须是 JSON 对象')
        if len(json.dumps([sample, schema], allow_nan=False).encode()) > MAX_TEST_BYTES:
            raise ValueError('输入样例与输出 Schema 合计须小于 64 KiB')
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise ValueError('输出 JSON Schema 无效') from exc
        return {'id': ident or uuid4().hex, 'name': name, 'protocol': 'http-json',
                'endpoint': str(endpoint), 'auth': auth, 'token': token, 'input': sample,
                'output_schema': schema}

    def save(self, payload):
        with self._transaction() as services:
            service = self._prepare(payload, services)
            services[service['id']] = service
            self._write(services)
        return self._public(service)

    def delete(self, ident):
        with self._transaction() as services:
            del services[ident]
            self._write(services)

    async def test(self, payload):
        service = self._prepare(payload, self._read())
        headers = {'Authorization': 'Bearer ' + service['token']} if service['token'] else {}
        try:
            async with ClientSession(timeout=ClientTimeout(total=15)) as session:
                async with session.post(service['endpoint'], json=service['input'], headers=headers,
                                        allow_redirects=False) as response:
                    if not 200 <= response.status < 300:
                        raise ValueError(f'测试请求返回 HTTP {response.status}')
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(8192):
                        body.extend(chunk)
                        if len(body) > MAX_TEST_BYTES:
                            raise ValueError('测试响应超过 64 KiB')
        except (ClientError, asyncio.TimeoutError) as exc:
            raise ValueError('测试连接失败，请检查地址、网络和认证配置') from exc
        try:
            result = json.loads(body)
            json.dumps(result, allow_nan=False)
        except (ValueError, RecursionError) as exc:
            raise ValueError('测试响应不是有效的 JSON') from exc
        try:
            validator = Draft202012Validator(service['output_schema'], registry=Registry())
            issue = next(validator.iter_errors(result), None)
        except Exception as exc:
            raise ValueError('无法校验输出 Schema，请检查引用和格式') from exc
        if issue:
            path = '.'.join(map(str, issue.absolute_path)) or '根节点'
            raise ValueError(f'响应不符合输出约定（{path[:120]}）')

    async def handle(self, request):
        if request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            raise web.HTTPForbidden()
        headers = {'Cache-Control': 'no-store'}
        try:
            if request.method == 'GET':
                return web.json_response({'services': self.list()}, headers=headers)
            if request.method == 'DELETE':
                self.delete(request.match_info['service_id'])
            else:
                payload = await request.json()
                if request.match_info.get('test'):
                    await self.test(payload)
                else:
                    return web.json_response({'service': self.save(payload)}, headers=headers)
            return web.json_response({'ok': True}, headers=headers)
        except KeyError:
            return web.json_response({'error': '找不到此服务'}, status=404, headers=headers)
        except (AttributeError, TypeError, ValueError, RecursionError) as exc:
            message = str(exc) if type(exc) is ValueError else '服务配置格式无效'
            return web.json_response({'error': message}, status=400, headers=headers)


class AuxiliaryModelsPlugin(BuiltinPlugin):
    name = 'auxiliary-models'
    provides = (AUXILIARY_MODELS,)
    web_routes = (
        ('GET', '/api/auxiliary-models', AUXILIARY_MODELS, 'handle'),
        ('POST', '/api/auxiliary-models', AUXILIARY_MODELS, 'handle'),
        ('POST', '/api/auxiliary-models/{test:test}', AUXILIARY_MODELS, 'handle'),
        ('DELETE', '/api/auxiliary-models/{service_id}', AUXILIARY_MODELS, 'handle'),
    )

    def __init__(self, config, *, data_dir):
        super().__init__(config)
        self.service = AuxiliaryModels(data_dir / 'auxiliary-models.json')

    def setup(self, ctx):
        ctx.provide(AUXILIARY_MODELS, self.service)
