"""Run and open a specific KKBot candidate using an isolated local instance."""
import asyncio
import os
import re
import shutil
import signal
import sys
import uuid
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout

from .git import checkout, remove_checkout

PREVIEW_ROOT = 'KKBOT_EVOLUTION_PREVIEW_ROOT'
PREVIEW_TOKEN = 'KKBOT_EVOLUTION_PREVIEW_TOKEN'
PREVIEW_LABEL = 'KKBOT_EVOLUTION_PREVIEW_LABEL'
ADDRESS = re.compile(r'^kkbot: http://127\.0\.0\.1:([0-9]{1,5})$', re.M)
BOOTSTRAP = """
import os
from pathlib import Path
from aiohttp import web
from kkbot.plugins.settings.paths import AppPaths

# Earlier candidates predate the preview data-directory setting.
AppPaths.default = classmethod(lambda cls: cls(Path(os.environ['KKBOT_EVOLUTION_PREVIEW_ROOT'])))
from kkbot.plugins.scheduler.main import Scheduler
from kkbot.plugins.server import websocket

async def disable_scheduler(self):
    pass

Scheduler.start = disable_scheduler
original_create_app = websocket.create_app

@web.middleware
async def preview_identity(request, handler):
    if request.method == 'GET' and request.path == '/api/evolution-preview':
        return web.json_response({'token': os.environ['KKBOT_EVOLUTION_PREVIEW_TOKEN'],
                                  'label': os.environ['KKBOT_EVOLUTION_PREVIEW_LABEL']},
                                 headers={'Cache-Control': 'no-store'})
    return await handler(request)

def create_app(**kwargs):
    app = original_create_app(**kwargs)
    app.middlewares.append(preview_identity)
    return app

websocket.create_app = create_app
from kkbot.cli import main
main()
"""


def recent_log(log):
    try:
        with log.open('rb') as stream:
            stream.seek(max(0, log.stat().st_size - 12000))
            return stream.read(12000).decode(errors='replace').strip()
    except OSError:
        return ''


@dataclass
class Trial:
    repo: Path
    directory: Path
    process: asyncio.subprocess.Process
    url: str


class Previews:
    def __init__(self, directory, source):
        self.directory = Path(directory)
        self.source = Path(source)
        self.items = {}
        self.lock = asyncio.Lock()

    async def _process(self, args, directory, env, log):
        with log.open('ab') as output:
            return await asyncio.create_subprocess_exec(
                *args, cwd=directory, env=env, stdin=asyncio.subprocess.DEVNULL,
                stdout=output, stderr=asyncio.subprocess.STDOUT, start_new_session=True)

    async def _stop(self, process):
        if process.returncode is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), 5)
        except asyncio.TimeoutError:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()

    async def _python(self, worktree, env, log):
        def content(directory, name):
            file = directory / name
            return file.read_bytes() if file.is_file() else None

        if all(content(worktree, name) == content(self.source, name)
               for name in ('pyproject.toml', 'uv.lock', '.python-version')):
            return sys.executable
        uv = shutil.which('uv')
        if not uv:
            raise ValueError('此版本依赖有变化，安装 uv 后可自动部署')
        if not (worktree / 'uv.lock').is_file():
            raise ValueError('此版本缺少 uv.lock，更新锁文件后可试用')
        env['UV_PROJECT_ENVIRONMENT'] = str(worktree.parent / 'venv')
        process = await self._process(
            [uv, 'sync', '--locked', '--no-default-groups', '--no-install-project'], worktree, env, log)
        try:
            if await asyncio.wait_for(process.wait(), 180):
                raise ValueError('安装版本依赖失败')
        finally:
            await self._stop(process)
        return str(worktree.parent / 'venv' / 'bin' / 'python')

    async def test_commit(self, task, commit, tests):
        directory = self.directory / uuid.uuid4().hex
        worktree = directory / 'source'
        repo = Path(task['directory'])
        await asyncio.to_thread(checkout, repo, worktree, commit)
        try:
            home = directory / 'home'
            home.mkdir()
            env = {k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'TMPDIR') or k.startswith('LC_')}
            env.update(HOME=str(home), PYTHONPATH=str(worktree), PYTHONUNBUFFERED='1')
            log = directory / 'pytest.log'
            python = await self._python(worktree, env, log)
            args = [python, '-m', 'pytest', '-q', *tests]
            if python != sys.executable:
                args = [shutil.which('uv'), 'run', '--no-project', '--python', python, '--with', 'pytest', 'python', *args[1:]]
            process = await self._process(args, worktree, env, log)
            try:
                code = await asyncio.wait_for(process.wait(), 900)
            except asyncio.TimeoutError:
                raise ValueError('代码测试超过 15 分钟\n' + recent_log(log)) from None
            finally:
                await self._stop(process)
            report = 'pytest -q ' + ' '.join(tests) + '\n' + recent_log(log)
            if code:
                raise ValueError(report)
            return report
        finally:
            await asyncio.to_thread(remove_checkout, repo, worktree, force=True)
            await asyncio.to_thread(shutil.rmtree, directory)

    async def _ready(self, process, log, token):
        async with ClientSession(timeout=ClientTimeout(total=2), trust_env=False) as client:
            while process.returncode is None:
                matches = list(ADDRESS.finditer(recent_log(log)))
                if matches:
                    port = int(matches[-1][1])
                    if 0 < port < 65536:
                        url = f'http://127.0.0.1:{port}'
                        try:
                            async with client.get(url + '/api/evolution-preview', allow_redirects=False) as response:
                                ready = response.status == 200 and (await response.json()).get('token') == token
                            if ready:
                                async with client.get(url + '/', allow_redirects=False) as response:
                                    if response.status == 200 and process.returncode is None:
                                        return url + '/'
                        except (ClientError, asyncio.TimeoutError, ValueError):
                            pass
                await asyncio.sleep(.2)
        raise ValueError('试用服务提前退出')

    async def _dispose(self, trial):
        await self._stop(trial.process)
        await asyncio.to_thread(remove_checkout, trial.repo, trial.directory / 'source', force=True)
        await asyncio.to_thread(shutil.rmtree, trial.directory)

    async def start(self, task, version):
        key = task['id'], version['number']
        async with self.lock:
            existing = self.items.get(key)
            if existing and existing.process.returncode is None:
                return existing.url
            if existing:
                del self.items[key]
                await self._dispose(existing)
            repo = Path(task['directory'])
            directory = self.directory / uuid.uuid4().hex
            worktree = directory / 'source'
            await asyncio.to_thread(checkout, repo, worktree, version['commit'])
            log = directory / 'server.log'
            token = uuid.uuid4().hex
            label = f"V{version['number']} · {version['commit'][:7]}"
            env = {key: value for key, value in os.environ.items()
                   if key in ('PATH', 'LANG', 'TMPDIR', 'SYSTEMROOT') or key.startswith('LC_')}
            env.update({PREVIEW_ROOT: str(directory / 'data'), PREVIEW_TOKEN: token,
                        PREVIEW_LABEL: label, 'PYTHONPATH': str(worktree), 'PYTHONUNBUFFERED': '1'})
            process = None
            try:
                python = await self._python(worktree, env, log)
                process = await self._process(
                    [python, '-c', BOOTSTRAP, 'start', '--port', '0'],
                    worktree, env, log)
                url = await asyncio.wait_for(self._ready(process, log, token), 45)
            except BaseException as exc:
                if process:
                    await self._stop(process)
                detail = recent_log(log)
                await asyncio.to_thread(remove_checkout, repo, worktree, force=True)
                await asyncio.to_thread(shutil.rmtree, directory)
                if isinstance(exc, asyncio.CancelledError):
                    raise
                reason = '等待试用服务就绪超时' if isinstance(exc, asyncio.TimeoutError) else str(exc)
                raise ValueError(reason + ('\n' + detail if detail else '')) from None
            self.items[key] = Trial(repo, directory, process, url)
            return url

    def running(self, task_id, version):
        trial = self.items.get((task_id, version))
        return trial.url if trial and trial.process.returncode is None else None

    async def open(self, task, version):
        url = await self.start(task, version)
        try:
            opened = await asyncio.to_thread(webbrowser.open_new_tab, url)
        except (OSError, webbrowser.Error):
            opened = False
        return {'url': url, 'browser_opened': opened}

    async def validate(self, task, version, steps, screenshot=None):
        url = await self.start(task, version)
        try:
            if not steps:
                return {'ok': True, 'checks': ['KKBot 首页通过 HTTP 就绪检查']}
            try:
                from playwright.async_api import Error, async_playwright, expect
            except ImportError:
                return {'ok': False, 'error': 'HTTP 检查通过。浏览器检查需要安装 Playwright。'}
            checks = []
            try:
                async with async_playwright() as playwright:
                    try:
                        browser = await playwright.chromium.launch()
                    except Error:
                        browser = await playwright.chromium.launch(channel='chrome')
                    try:
                        page = await browser.new_page()

                        async def only_trial(route):
                            if route.request.url.startswith(url):
                                await route.continue_()
                            else:
                                await route.abort()

                        await page.route('**/*', only_trial)
                        page.set_default_timeout(3500)
                        await page.goto(url, wait_until='domcontentloaded')
                        for step in steps:
                            action = step['action']
                            if action == 'inspect':
                                checks.append({'action': action, 'text': (await page.locator('body').inner_text())[:6000]})
                                continue
                            target = page.locator(step['selector'])
                            if action == 'click':
                                await target.click()
                            elif action == 'fill':
                                await target.fill(step['value'])
                            elif action == 'press':
                                await target.press(step['value'])
                            elif action == 'expect_visible':
                                await target.wait_for(state='visible')
                            else:
                                await expect(target).to_have_text(step['value'], timeout=3500)
                            checks.append({'action': action, 'selector': step['selector']})
                        if screenshot is not None:
                            await page.screenshot(path=str(screenshot), timeout=3500)
                    finally:
                        await browser.close()
            except (Error, AssertionError) as exc:
                return {'ok': False, 'checks': checks, 'error': str(exc)[:3000]}
            return {'ok': True, 'checks': checks}
        finally:
            await self.stop(task['id'], version['number'])

    async def stop(self, task_id, version):
        async with self.lock:
            if trial := self.items.pop((task_id, version), None):
                await self._dispose(trial)

    async def close(self):
        for task_id, version in list(self.items):
            await self.stop(task_id, version)
