import asyncio
import os

import pytest
from aiohttp.test_utils import TestServer

from kkbot.plugins.workbench.main import Workbench
from tests.test_creation import server


def test_workspace_context(tmp_path):
    root = tmp_path.resolve()
    service = Workbench(root, lambda _: root)
    (root / 'docs').mkdir()
    (root / 'docs/notes.md').write_text('project notes' * 1200)
    (root / 'outside').symlink_to(root / 'docs/notes.md')
    (root / '.secret').write_text('private')
    context = service.context(root, {'tool': 'files', 'file': 'docs/notes.md', 'directories': ['docs']})
    assert 'project notes' in context and '内容已截断' in context and len(context) < 13000
    assert '.secret' not in context and 'outside' not in context
    for path in ['../notes.md', '.secret', '/etc/passwd', 'sessions/private', 'uploads/file']:
        with pytest.raises(ValueError):
            service.context(root, {'tool': 'files', 'file': path})
    assert 'project notes' not in service.context(root, {'tool': 'files', 'file': 'outside'})
    assert 'project notes' not in service.context(root, {'tool': 'terminal', 'file': 'docs/notes.md'})
    overview = service.context(root, {'tool': 'home', 'file': 'docs/notes.md'})
    assert '工作空间首页' in overview and 'project notes' not in overview
    assert 'daily task' in service.context(root, {'tool': 'board', 'board': 'daily task'})


@pytest.mark.skipif(os.environ.get('KKBOT_TEST_BROWSER') != '1', reason='requires Chrome')
def test_workspace_split_chat(tmp_path):
    from playwright.async_api import async_playwright

    prompts = []

    class Model:
        async def stream(self, messages, tools, emit):
            prompts.append(messages[-1]['content'])
            if len(prompts) == 1:
                target.write_text('revised text')
            return {'role': 'assistant', 'content': f'workspace reply {len(prompts)}'}

    async def check():
        nonlocal target
        app, paths = server(tmp_path, Model())
        target = paths.workspace / 'note.txt'
        target.write_text('original text')
        async with TestServer(app) as host, async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1360, 'height': 850})
                page.set_default_timeout(6000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                requests = []
                page.on('request', lambda req: requests.append(req.url))
                await page.goto(str(host.make_url('/#workspace')))
                panel = page.locator('#workbench')
                home = panel.get_by_role('tab', name='工作空间首页')
                await home.wait_for()
                assert await panel.get_by_role('tab').count() == 1
                assert await panel.locator('.workbench-project').count() == 3
                await page.wait_for_function('''() => [...document.querySelectorAll('.workbench-project use')]
                    .every(icon => icon.getBBox().width > 0)''')
                assert not any('/api/workbench/' in url or url.endswith(('/workbench/terminal.js',
                               '/task-board/main.js', '/workbench/files.js')) for url in requests)
                await panel.get_by_role('button', name='文件系统', exact=True).click()
                await panel.get_by_text('note.txt', exact=True).first.click()
                await panel.get_by_text('original text', exact=True).wait_for()
                assert not await page.locator('.workbench-toggle').count()
                assert await page.locator('.artifact-toggle').is_visible()
                assert await page.evaluate("""() => document.querySelector('#composer').getBoundingClientRect().right
                    <= document.querySelector('#workbench').getBoundingClientRect().left""")
                toggle = page.locator('.page-chat-toggle')
                toolbar = page.locator('.conversation-toolbar')
                assert (await toolbar.bounding_box())['y'] == (await panel.bounding_box())['y']
                await toggle.click()
                assert not await toolbar.is_visible()
                assert await panel.get_by_role('button', name='展开 Agent 对话').is_visible()
                await panel.get_by_text('original text', exact=True).wait_for()
                await toggle.click()
                await toolbar.get_by_role('button', name='轨迹').click()
                assert await panel.is_visible()
                await toolbar.get_by_role('button', name='对话', exact=True).click()
                await page.set_viewport_size({'width': 390, 'height': 780})
                await page.locator('.page-only').wait_for()
                await toggle.click()
                assert not await panel.is_visible() and await toolbar.is_visible()
                await toggle.click()
                await panel.get_by_text('original text', exact=True).wait_for()
                await page.set_viewport_size({'width': 1360, 'height': 850})
                await page.locator('.page-split').wait_for()
                plus = panel.get_by_role('button', name='新建标签页')
                files = await panel.get_by_role('tab', name='文件系统').bounding_box()
                assert 0 <= (await plus.bounding_box())['x'] - files['x'] - files['width'] < 10
                await plus.click()
                assert await panel.get_by_role('tab', name='新标签页', selected=True).count() == 1
                assert await panel.get_by_role('tabpanel').locator('.workbench-project').count() == 3
                assert not any(url.endswith('/workbench/terminal.js') for url in requests)
                await plus.click()
                await panel.get_by_role('tab', name='新标签页').last.hover()
                await panel.get_by_role('button', name='关闭新标签页').last.click()
                await panel.get_by_role('button', name='终端', exact=True).click()
                assert await panel.get_by_role('tab').count() == 3
                await panel.get_by_text('启动终端').wait_for()
                await home.click()
                await panel.get_by_role('button', name='任务看板', exact=True).click()
                await page.frame_locator('.task-board-frame').locator('body').wait_for()
                await plus.click()
                await panel.get_by_role('button', name='文件系统', exact=True).click()
                assert await panel.get_by_role('tab').count() == 4
                await panel.get_by_text('original text', exact=True).wait_for()
                await page.fill('#prompt', '修改当前文件')
                await page.click('#send')
                await page.get_by_text('workspace reply 1', exact=True).first.wait_for()
                assert 'original text' in prompts[0] and 'note.txt' in prompts[0]
                await page.locator('#task-artifacts .change-patch').get_by_text('+revised text').wait_for()
                assert not await panel.is_visible()
                await page.locator('.artifact-toggle').click()
                await panel.get_by_text('revised text', exact=True).wait_for()
                await page.locator('.artifact-toggle').click()
                await page.locator('.rail-link[href="#workspace"]').click()
                await panel.wait_for()
                await panel.get_by_role('tab', name='任务看板').click()
                await page.fill('#prompt', '总结当天看板')
                await page.click('#send')
                await page.get_by_text('workspace reply 2', exact=True).first.wait_for()
                assert '当前看板' in prompts[1] and 'date' in prompts[1]
                async def close_tab(label):
                    tab = panel.get_by_role('tab', name=label)
                    button = panel.get_by_role('button', name='关闭' + label, exact=True)
                    await plus.hover()
                    assert await button.evaluate('el => getComputedStyle(el).opacity') == '0'
                    await tab.hover()
                    assert await button.evaluate('el => getComputedStyle(el).opacity') == '1'
                    await button.click()
                    if await panel.is_visible():
                        await tab.wait_for(state='detached')

                await close_tab('终端')
                assert await panel.get_by_role('tab', name='任务看板', selected=True).count() == 1
                await close_tab('任务看板')
                await panel.get_by_text('revised text', exact=True).wait_for()
                await home.click()
                await panel.get_by_role('button', name='终端', exact=True).click()
                await panel.get_by_text('启动终端').wait_for()
                await close_tab('工作空间首页')
                await close_tab('终端')
                await close_tab('文件系统')
                await home.wait_for()
                await close_tab('工作空间首页')
                assert not await panel.is_visible()
                await page.fill('#prompt', '回到首页')
                await page.click('#send')
                await page.get_by_text('workspace reply 3', exact=True).first.wait_for()
                assert prompts[2] == '回到首页'
                assert not errors
            finally:
                await browser.close()
    target = None
    asyncio.run(check())
