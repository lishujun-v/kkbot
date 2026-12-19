import asyncio
import os
import runpy
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.desktop.launcher import DesktopSession
from tests.test_creation import server

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_resources_are_self_contained(tmp_path, monkeypatch):
    from kkbot.plugins.agent.context.skills import PROJECT_SKILLS
    from kkbot.plugins.server.http import ASSETS
    from kkbot.plugins.settings.paths import AppPaths, initialize

    monkeypatch.chdir(tmp_path)
    package = ROOT / 'kkbot'
    assert ASSETS == package / 'webui'
    assert PROJECT_SKILLS == package / 'data/skills'
    assert (ASSETS / 'index.html').is_file()
    assert (PROJECT_SKILLS / 'create_app/references/manifest.md').is_file()
    paths = initialize(AppPaths(tmp_path / '.kkbot'), legacy_data=tmp_path / 'missing')
    template = package / 'plugins/agent/context/prompt/system_prompt.md'
    assert (paths.data / 'system_prompt.md').read_bytes() == template.read_bytes()
    assert not list((paths.data / 'skills').iterdir())


def test_session_gate_and_retired_features(tmp_path):
    async def check():
        app, paths = server(tmp_path, None)
        session = DesktopSession()
        session.configure(app)
        async with TestClient(TestServer(app)) as client:
            assert (await client.get('/api/sessions')).status == 401
            assert (await client.get('/api/ws')).status == 401
            assert (await client.get('/api/sessions', headers={'Host': 'other.invalid'})).status == 403
            cookies = {f'kkbot_{client.server.port}': session.session}
            assert (await client.get('/api/sessions', cookies=cookies,
                                     headers={'Origin': 'https://other.invalid'})).status == 403
            assert (await client.get('/api/sessions', cookies={
                f'kkbot_{client.server.port}': DesktopSession().session})).status == 401
            assert (await client.get('/api/sessions', cookies=cookies)).status == 200
            for path in ('/api/evolution', '/api/evolution/indicator', '/api/evolution-preview',
                         '/api/plugins', '/api/plugin-management', '/plugins/inspection/main.js',
                         '/plugins/settings/plugins/main.js', '/plugins/evolution/main.js'):
                assert (await client.get(path, cookies=cookies)).status == 404, path
            assert not (paths.workspace / 'evolution').exists()
    asyncio.run(check())


def test_site_release_contains_only_public_files(tmp_path):
    site = runpy.run_path(str(ROOT / 'packaging/build_site.py'))
    site['build'](tmp_path)
    assert {p.name for p in (tmp_path / 'site').iterdir()} == set(site['FILES'])
    for file in ('index.html', 'demo.js', 'site.css'):
        data = (tmp_path / 'site' / file).read_text()
        for term in ('/api/', 'WebSocket', 'localhost', '127.0.0.1', '自我进化', '插件管理'):
            assert term not in data


@pytest.mark.skipif(os.environ.get('KKBOT_TEST_BROWSER') != '1', reason='requires Chrome')
def test_static_site_navigation(tmp_path):
    from playwright.async_api import async_playwright

    async def check():
        runpy.run_path(str(ROOT / 'packaging/build_site.py'))['build'](tmp_path)
        app = web.Application()
        app.router.add_static('/', tmp_path / 'site')
        async with TestServer(app) as host, async_playwright() as driver:
            browser = await driver.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page()
                errors, requests = [], set()
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                page.on('websocket', lambda ws: errors.append(ws.url))
                page.on('request', lambda req: requests.add(req.url))
                await page.goto(str(host.make_url('/index.html')))
                for width in (390, 1360):
                    await page.set_viewport_size({'width': width, 'height': 840})
                    buttons = await page.locator('nav button').all()
                    assert len(buttons) == 7
                    for button in buttons:
                        await button.click()
                        assert await button.get_attribute('aria-pressed') == 'true'
                        assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    await page.locator('summary').click()
                assert not errors
                assert requests == {str(host.make_url('/' + f)) for f in ('index.html', 'demo.js', 'site.css', 'logo.png')}
            finally:
                await browser.close()
    asyncio.run(check())


def test_website_releases_are_explicit(tmp_path):
    build = runpy.run_path(str(ROOT / 'packaging/build_site.py'))['build']
    package = tmp_path / 'kkbot-0.1.0-linux-amd64.deb'
    package.write_bytes(b'test')
    windows = tmp_path / 'kkbot-0.1.0-windows-x64-wsl2.zip'
    windows.write_bytes(b'windows')
    build(tmp_path, [package, windows], preview=True)
    assert 'WSL 2' in (tmp_path / 'site/index.html').read_text()
    index = tmp_path / 'site/index.html'
    assert index.read_text().count('测试版下载') == 3
    assert (index.parent / package.name).read_bytes() == b'test'
    assert (index.parent / (package.name + '.sha256')).is_file()
    with pytest.raises(ValueError):
        build(tmp_path, [tmp_path / 'settings.yaml'])
    assert '测试版下载' in index.read_text()
    build(tmp_path)
    assert not (index.parent / package.name).exists()
    assert '下载' not in index.read_text()
    assert 'Windows' not in index.read_text()


def test_electron_parent_disconnect_stops_session(monkeypatch, capsys):
    from io import BytesIO
    import json
    from types import SimpleNamespace

    session = DesktopSession()
    monkeypatch.setattr('sys.stdin', SimpleNamespace(buffer=BytesIO()))
    asyncio.run(session.ready('http://127.0.0.1:8765'))
    prefix, data = capsys.readouterr().out.split(' ', 1)
    assert prefix == 'KKBOT_READY'
    assert json.loads(data) == dict(url='http://127.0.0.1:8765', session=session.session)


def test_retired_wsl_download_rejected(tmp_path):
    build = runpy.run_path(str(ROOT / 'packaging/build_site.py'))['build']
    legacy = tmp_path / 'kkbot-0.1.0-windows-wsl-x64.zip'
    legacy.write_bytes(b'legacy')
    with pytest.raises(ValueError):
        build(tmp_path, [legacy])
