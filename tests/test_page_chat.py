import asyncio
import os

import pytest
from aiohttp.test_utils import TestServer

from kkbot.plugins.workbench.main import Workbench
from tests.test_creation import server
from tests.test_kkapps import package_at


def test_page_context(tmp_path):
    root = tmp_path.resolve()
    service = Workbench(root, lambda _: root)
    (root / 'notes.md').write_text('selected document')
    page = {'page': 'materials', 'snapshot': 'graph'}
    assert 'selected document' not in service.context(root, page, page=True)
    files = {'file': 'notes.md'}
    assert 'selected document' in service.context(root, dict(page, files=files), page=True)
    for invalid in [None, dict(page, page='unknown'), dict(page, snapshot='x' * 12001),
                    dict(page, files={'file': '../notes.md'}), dict(page, page='plugins', files=files)]:
        with pytest.raises(ValueError):
            service.context(root, invalid, page=True)


@pytest.mark.skipif(os.environ.get('KKBOT_TEST_BROWSER') != '1', reason='requires Chrome')
def test_feature_page_chat(tmp_path):
    from playwright.async_api import async_playwright

    prompts = []

    class Model:
        async def stream(self, messages, tools, emit):
            prompts.append(messages[-1]['content'])
            return {'role': 'assistant', 'content': f'page reply {len(prompts)}'}

    async def check():
        app, paths = server(tmp_path, Model())
        package = package_at(paths.apps)
        with (package / 'web/index.html').open('a') as app_page:
            app_page.write('<h1>Demo project</h1><button><span data-private>secret-label</span></button>'
                           '<input value="secret-input"><h2 hidden>secret-hidden</h2>')
        (paths.workspace / 'selected.md').write_text('project-specific notes')
        async with TestServer(app) as host, async_playwright() as driver:
            browser = await driver.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1360, 'height': 850})
                page.set_default_timeout(5000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                await page.route('**/api/plugins', lambda route: route.fulfill(json={'graph': {
                    'plugins': [{'name': '测试插件', 'id': 'example', 'status': '运行中',
                                 'inject': ['service.example'], 'provides': []}], 'edges': []}}))
                await page.route('**/api/schedules', lambda route: route.fulfill(json={'schedules': [
                    {'id': 'job', 'prompt': '整理昨日笔记', 'next_at': 1700000000, 'enabled': True}]}))
                await page.goto(str(host.make_url('/')))
                dock = page.locator('#page-dock')
                toggle = page.locator('.page-chat-toggle')

                async def ask():
                    number = len(prompts) + 1
                    await page.fill('#prompt', '当前页面有什么？')
                    await page.click('#send')
                    await page.get_by_text(f'page reply {number}', exact=True).first.wait_for()
                    return prompts[-1]

                for key, label in [('schedules', '定时任务'), ('creation', '创作中心'), ('discussion', '讨论空间'),
                                   ('evolution', '自我进化'), ('plugins', '插件'), ('kkapps', 'KKApps'), ('materials', '资料空间')]:
                    await page.locator(f'.rail-link[href="#{key}"]').click()
                    await dock.locator('.navigation-page:not([hidden]):not([role=status])').wait_for()
                    assert not await dock.locator("header h1:visible, .plugins-header:visible").count()
                    assert await page.evaluate("""() => document.querySelector('#composer').getBoundingClientRect().right
                        <= document.querySelector('#page-dock').getBoundingClientRect().left""")
                    assert await page.evaluate('''() => {
                        const dock = document.querySelector('#page-dock').getBoundingClientRect();
                        const bar = document.querySelector('.conversation-toolbar').getBoundingClientRect();
                        const side = document.querySelector('.artifact-toggle').getBoundingClientRect();
                        return bar.top === dock.top && bar.right <= dock.left && side.right <= dock.left;
                    }''')
                    await toggle.click()
                    assert not await page.locator('.conversation-toolbar').is_visible()
                    assert await dock.get_by_role('button', name='展开 Agent 对话').is_visible()
                    assert not await page.locator('#composer').is_visible()
                    assert await dock.is_visible()
                    await toggle.click()
                    if key == 'plugins':
                        await dock.locator('.plugin-section-title').click()
                        await dock.locator('.plugin-flow-steps').wait_for()
                        await dock.locator('.plugin-node').click()
                    if key == 'creation':
                        await dock.locator('.creation-filters button').first.wait_for()
                        assert await dock.locator('.creation-toolbar').evaluate('''bar => {
                            const controls = ['.creation-filters', 'input', '.creation-primary'];
                            const centers = controls.map(selector => {
                                const rect = bar.querySelector(selector).getBoundingClientRect();
                                return rect.y + rect.height / 2;
                            });
                            return Math.max(...centers) - Math.min(...centers) < 2;
                        }''')
                    if key == 'schedules':
                        await dock.get_by_text('整理昨日笔记').wait_for()
                    if key == 'kkapps':
                        await dock.locator('.kkapps-app-tile').click()
                        await dock.frame_locator('iframe').get_by_text('Start').wait_for()
                    if key == 'materials':
                        toolbar = dock.locator('.materials-page > header')
                        for width in (390, 1360):
                            await page.set_viewport_size({'width': width, 'height': 850})
                            await page.locator('.page-only' if width == 390 else '.page-split').wait_for()
                            assert await toolbar.evaluate('''bar => bar.scrollWidth <= bar.clientWidth &&
                                ['.materials-tabs', '.materials-view', '.materials-search'].every(selector => {
                                  const rect = bar.querySelector(selector).getBoundingClientRect();
                                  const parent = bar.getBoundingClientRect();
                                  return rect.width > 0 && Math.abs(rect.y + rect.height/2 - parent.y - parent.height/2) < 2;
                                })''')
                        await toolbar.get_by_role('button', name='列表').click()
                        await toolbar.get_by_role('button', name='3D 图谱').click()
                        await dock.get_by_role('button', name='文件', exact=True).click()
                        assert not await toolbar.locator('.materials-view').is_visible()
                        await dock.get_by_text('selected.md', exact=True).first.click()
                        await dock.get_by_text('project-specific notes').wait_for()
                    await page.screenshot(path=str(tmp_path / f'{key}-split.png'))
                    prompt = await ask()
                    assert label in prompt
                    if key == 'plugins':
                        assert 'service.example' in prompt
                    if key == 'schedules':
                        assert '整理昨日笔记' in prompt
                    if key == 'kkapps':
                        assert 'local.timer' in prompt and 'Start' in prompt and 'Demo project' in prompt
                        assert 'secret-' not in prompt
                    if key == 'materials':
                        assert 'project-specific notes' in prompt and 'local.timer' not in prompt
                await page.set_viewport_size({'width': 390, 'height': 780})
                await page.locator('.page-only').wait_for()
                await toggle.click()
                assert not await dock.is_visible()
                assert 'project-specific notes' in await ask()
                await toggle.click()
                await dock.get_by_text('project-specific notes').wait_for()
                await page.locator('.rail-link[href="./"]').click()
                assert '页面快照' not in await ask()
                assert not errors
            finally:
                await browser.close()

    asyncio.run(check())
