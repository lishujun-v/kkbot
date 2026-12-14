import asyncio
import os
import wave

import pytest
from aiohttp.test_utils import TestServer

from kkbot.plugins.artifacts.http import recorded_preview
from kkbot.plugins.artifacts.main import WorkspaceArtifacts, file_version
from tests.test_artifacts import PIXEL_PNG
from tests.test_creation import server


def test_delivery_assets_require_matching_recorded_versions(tmp_path):
    root = tmp_path.resolve()
    artifacts = WorkspaceArtifacts(root)
    page = root / 'page.html'
    page.write_text('<img src="a.png"><img src="b.png"><img src="c.png">')
    for name in ['a.png', 'b.png', 'c.png']:
        (root / name).write_bytes(PIXEL_PNG)
    records = {p.name: {'path': p.name, 'version': file_version(p.stat())}
               for p in [page, root / 'a.png', root / 'b.png']}
    (root / 'b.png').write_bytes(b'new version')
    body, mime, status = recorded_preview(artifacts, root, records, page.name, True)
    assert (mime, status) == ('application/json', 200)
    assert body.count(b'data:image/png;base64,') == 1


@pytest.mark.skipif(os.environ.get('KKBOT_TEST_BROWSER') != '1', reason='requires Chrome')
def test_delivery_preview(tmp_path):
    from playwright.async_api import async_playwright

    html = ('<link rel="stylesheet" href="page.css"><h1>网页</h1><img src="pixel.png">'
            '<script>document.body.textContent="unexpected"</script>')

    class Model:
        async def stream(self, messages, tools, emit):
            for name, text in [('readme.md', '# 标题'), ('page.html', html), ('page.css', 'h1{color:blue}'),
                               ('table.csv', '名称,数量\n苹果,3'), ('icon.svg',
                               '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12"/>')]:
                (paths.workspace / name).write_text(text)
            (paths.workspace / 'pixel.png').write_bytes(PIXEL_PNG)
            with wave.open(str(paths.workspace / 'silent.wav'), 'wb') as audio:
                audio.setparams((1, 1, 8000, 0, 'NONE', ''))
                audio.writeframes(bytes([128]) * 80000)
            return {'role': 'assistant', 'content': '已交付文件'}

    async def check():
        nonlocal paths
        app, paths = server(tmp_path, Model())
        async with TestServer(app) as host, async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1360, 'height': 850})
                page.set_default_timeout(5000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                await page.goto(str(host.make_url('/')))
                await page.fill('#prompt', '生成文件')
                await page.click('#send')
                panel = page.locator('#task-artifacts')
                preview = panel.locator('.workbench-preview:visible')
                switch = panel.locator('.workbench-view-switch:visible')

                async def open_file(name):
                    await page.locator(f'.artifact-link[data-artifact-path="{name}"]').first.click()
                    await preview.wait_for()

                await open_file('readme.md')
                await preview.get_by_role('heading', name='标题').wait_for()
                await switch.click()
                assert await preview.locator('pre').inner_text() == '# 标题'
                await open_file('page.html')
                frame = preview.frame_locator('iframe')
                await frame.locator('h1').wait_for()
                assert await frame.locator('h1').evaluate('h => getComputedStyle(h).color') == 'rgb(0, 0, 255)'
                assert await frame.locator('img').evaluate('async img => {await img.decode();return img.naturalWidth}') == 1
                await switch.click()
                assert await preview.locator('pre').inner_text() == html
                await switch.click()
                await frame.locator('h1').wait_for()
                await open_file('table.csv')
                await preview.get_by_role('cell', name='苹果').wait_for()
                await switch.click()
                assert '苹果,3' in await preview.inner_text()
                await open_file('pixel.png')
                assert not await switch.count()
                await preview.locator('img').click()
                await preview.locator('img.original-size').wait_for()
                await open_file('icon.svg')
                await switch.click()
                assert '<svg' in await preview.inner_text()
                await panel.get_by_role('tab', name='readme.md').click()
                assert await switch.inner_text() == '预览'
                await switch.click()
                await preview.get_by_role('heading', name='标题').wait_for()
                await open_file('silent.wav')
                audio = panel.locator('audio')
                await audio.evaluate('a => a.play()')
                await panel.get_by_role('button', name='关闭任务侧栏').click()
                assert await audio.evaluate('a => a.paused')
                assert not errors
            finally:
                await browser.close()

    paths = None
    asyncio.run(check())
