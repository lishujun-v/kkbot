"""Task-owned sequential client for Playwright MCP's JSON-lines stdio transport."""
import asyncio
import json
import os
import shutil
from pathlib import Path

from ....settings.paths import AppPaths


TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 4000}
URL = {**TEXT, 'pattern': '^https?://[^\\s]+'}
INDEX = {'type': 'integer', 'minimum': 0}
ACTIONS = {
    'tabs': ('browser_tabs', {'action': 'list'}, {}),
    'open': ('browser_tabs', {'action': 'new'}, {'url': URL}),
    'select': ('browser_tabs', {'action': 'select'}, {'index': INDEX}),
    'navigate': ('browser_navigate', {}, {'url': URL}),
    'snapshot': ('browser_snapshot', {}, {}),
    'click': ('browser_click', {}, {'target': TEXT}),
    'fill': ('browser_type', {}, {'target': TEXT, 'text': {'type': 'string', 'maxLength': 8000}}),
    'press': ('browser_press_key', {}, {'key': TEXT}),
}
SCHEMA = {'type': 'object', 'properties': {'action': {'enum': list(ACTIONS)},
          **{key: schema for _, _, fields in ACTIONS.values() for key, schema in fields.items()}},
          'required': ['action'], 'additionalProperties': False,
          'oneOf': [{'properties': {'action': {'const': action}, **fields}, 'required': list(fields),
                     'additionalProperties': False} for action, (_, _, fields) in ACTIONS.items()]}


class BrowserSession:
    def __init__(self, data_dir=None):
        self.mode = os.getenv('KKBOT_BROWSER_MODE', 'persistent')
        data_dir = Path(data_dir) if data_dir else AppPaths.default().data
        self.profile = (data_dir.parent if data_dir.name == 'data' else data_dir) / 'browser'
        self.process = None
        self.sequence = 0
        self.lock = asyncio.Lock()

    async def close(self):
        process, self.process = self.process, None
        if process is None:
            return
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 5)
        except asyncio.TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()

    async def _send(self, message):
        self.process.stdin.write((json.dumps({'jsonrpc': '2.0', **message}) + '\n').encode())
        await self.process.stdin.drain()

    async def _request(self, method, params):
        self.sequence += 1
        await self._send({'id': self.sequence, 'method': method, 'params': params})
        while line := await self.process.stdout.readline():
            reply = json.loads(line)
            if 'method' in reply:
                if 'id' in reply:
                    await self._send({'id': reply['id'], 'error': {'code': -32601, 'message': 'Unsupported request'}})
                continue
            if reply.get('id') == self.sequence:
                if 'error' in reply:
                    raise ValueError(str(reply['error'].get('message', 'MCP request failed'))[:500])
                return reply['result']
        hint = '扩展连接' if self.mode == 'extension' else 'Chrome 安装和专用浏览器目录权限'
        raise ValueError(f'Playwright MCP 已断开，请检查 Node.js 版本及{hint}。')

    def _launch_args(self):
        if self.mode == 'extension':
            return ['--extension']
        if self.mode not in ('persistent', 'headless'):
            raise ValueError('KKBOT_BROWSER_MODE 仅支持 persistent、headless 或 extension。')
        self.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        args = ['--browser', 'chrome', '--user-data-dir', str(self.profile)]
        if self.mode == 'headless':
            args.append('--headless')
        return args

    async def _start(self):
        cli = AppPaths.default().root / 'tools/playwright/node_modules/@playwright/mcp/cli.js'
        node = shutil.which('node')
        if not node or not cli.is_file():
            raise ValueError('需要 Node.js 20+ 和 Playwright MCP，请按 README 的本地浏览器说明安装。')
        # Keep proxy and origin policies, but don't inherit a different browser or profile.
        env = os.environ.copy()
        if self.mode != 'extension':
            for key in ('CDP_ENDPOINT', 'ENDPOINT', 'CONFIG', 'EXTENSION', 'EXTENSION_TOKEN',
                        'ISOLATED', 'HEADLESS', 'STORAGE_STATE', 'EXECUTABLE_PATH'):
                env.pop(f'PLAYWRIGHT_MCP_{key}', None)
        self.process = await asyncio.create_subprocess_exec(
            node, str(cli), *self._launch_args(), stdin=asyncio.subprocess.PIPE, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=4 * 1024 * 1024)
        await self._request('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                           'clientInfo': {'name': 'kkbot', 'version': '0.1.0'}})
        await self._send({'method': 'notifications/initialized'})

    async def use(self, action, **fields):
        tool, defaults, _ = ACTIONS[action]
        return await self.call(tool, {**defaults, **fields})

    async def call(self, tool, arguments):
        async with self.lock:
            try:
                if self.process is None:
                    await self._start()
                result = await self._request('tools/call', {'name': tool, 'arguments': arguments})
            except (Exception, asyncio.CancelledError):
                await self.close()
                raise
            content = '\n'.join(item['text'] for item in result.get('content', []) if item.get('type') == 'text')
            if result.get('isError') and 'Browser is already in use for' in content:
                return {'error': 'kkbot 专用浏览器正被占用，请等待其他浏览器任务结束后重试。'}
            return {'error' if result.get('isError') else 'content': content[:12000],
                    'truncated': len(content) > 12000, 'untrusted': True}
