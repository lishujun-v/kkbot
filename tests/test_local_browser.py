"""Exercise the registered tool against the installed MCP with a temporary profile."""
import asyncio
import json
import os

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from types import SimpleNamespace

from kkbot.plugins.agent.environment import ENVIRONMENT
from kkbot.plugins.agent.tools.browser import BrowserToolPlugin
from kkbot.plugins.agent.tools.browser.playwright import BrowserSession
from kkbot.plugins.agent.tools.registry import ToolRegistry


def test_browser_profile_modes(monkeypatch, tmp_path):
    monkeypatch.delenv('KKBOT_BROWSER_MODE', raising=False)
    profile = tmp_path / 'browser'
    args = ['--browser', 'chrome', '--user-data-dir', str(profile)]
    assert BrowserSession(tmp_path / 'data')._launch_args() == args
    assert profile.is_dir()
    monkeypatch.setenv('KKBOT_BROWSER_MODE', 'headless')
    assert BrowserSession(tmp_path / 'data')._launch_args() == [*args, '--headless']
    monkeypatch.setenv('KKBOT_BROWSER_MODE', 'extension')
    assert BrowserSession(tmp_path / 'other')._launch_args() == ['--extension']
    assert not (tmp_path / 'other').exists()
    monkeypatch.setenv('KKBOT_BROWSER_MODE', 'invalid')
    with pytest.raises(ValueError, match='KKBOT_BROWSER_MODE'):
        BrowserSession(tmp_path)._launch_args()


@pytest.mark.skipif(os.getenv('KKBOT_TEST_LOCAL_BROWSER') != '1', reason='requires local Playwright MCP and Chrome')
def test_local_browser_session(monkeypatch, tmp_path):
    monkeypatch.delenv('KKBOT_BROWSER_MODE', raising=False)
    monkeypatch.setenv('PLAYWRIGHT_MCP_EXTENSION', '1')
    spawn = asyncio.create_subprocess_exec
    processes = []

    async def temporary_browser(node, cli, *args, **kwargs):
        assert args == ('--browser', 'chrome', '--user-data-dir', str(tmp_path / 'browser'))
        assert 'PLAYWRIGHT_MCP_EXTENSION' not in kwargs['env']
        process = await spawn(node, cli, *args, '--headless', **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', temporary_browser)
    registry = ToolRegistry()
    cleanup = []

    services = {'tool.registry': registry, ENVIRONMENT: (SimpleNamespace(browser_preview=None, data_dir=tmp_path / 'data'), None)}

    class Context:
        def get(self, name):
            return services[name]

        effect = staticmethod(cleanup.append)

    async def page(request):
        if request.cookies.get('session') == 'saved':
            return web.Response(text='Returning user', content_type='text/html')
        response = web.Response(text='<label>Name<input></label><button onclick="this.textContent=document.querySelector(\'input\').value">Show</button>', content_type='text/html')
        response.set_cookie('session', 'saved', max_age=600)
        return response

    async def run():
        BrowserToolPlugin({}).setup(Context())
        assert [t['function']['name'] for t in registry.definitions()] == ['browser_use']
        app = web.Application()
        app.router.add_get('/', page)

        async def call(action, **fields):
            result = await registry.invoke('browser_use', json.dumps({'mode': 'local', 'operation': dict(action=action, **fields)}), timeout=30)
            assert 'error' not in result, result
            return result['content']

        try:
            async with TestServer(app) as server:
                await call('open', url=str(server.make_url('/')))
                await call('fill', target='input', text='Verified')
                await call('click', target='button')
                assert 'Verified' in await call('snapshot')
                assert len(processes) == 1
                cleanup.pop()()
                await cleanup.pop()()
                assert processes[0].returncode is not None
                BrowserToolPlugin({}).setup(Context())
                await call('open', url=str(server.make_url('/')))
                assert 'Returning user' in await call('snapshot')
                assert len(processes) == 2
        finally:
            cleanup.pop()()
            await cleanup.pop()()
        assert processes[-1].returncode is not None

    asyncio.run(run())


@pytest.mark.parametrize(('allowed', 'modes'), [
    (None, {'local', 'kkapps'}), (('local_browser',), {'local'}),
    (('browser_use',), {'kkapps'}), ((), set()),
])
def test_browser_modes_respect_existing_capabilities(allowed, modes):
    from jsonschema import Draft202012Validator

    config = SimpleNamespace(allowed_tools=allowed, browser_preview=object())
    registry = ToolRegistry(config)
    services = {'tool.registry': registry, ENVIRONMENT: (config, None)}

    class Context:
        get = staticmethod(services.__getitem__)
        effect = staticmethod(lambda cleanup: None)

    BrowserToolPlugin({}).setup(Context())
    tools = registry.definitions()
    assert len(tools) == int(bool(modes))
    if tools:
        schema = Draft202012Validator(tools[0]['function']['parameters'])
        preview = {'app_id': 'test.app', 'steps': [{'action': 'inspect'}]}
        assert schema.is_valid(preview) == ('kkapps' in modes)
        assert schema.is_valid(dict(preview, mode='kkapps')) == ('kkapps' in modes)
        assert schema.is_valid({'mode': 'local', 'operation': {'action': 'tabs'}}) == ('local' in modes)
        assert not schema.is_valid(dict(preview, mode='local'))
