import asyncio
import json
import os
import time

import pytest
from aiohttp.test_utils import TestServer

from kkbot.plugins.notifications.main import Notifications
from tests.test_creation import server


def test_notifications_are_bounded_and_redacted():
    feed = Notifications()
    event = dict(session_id='chat', run_id='r', request_id='a', command='private')
    feed.observe(dict(event, type='approval_request'))
    feed.observe(dict(event, type='approval_request'))
    feed.observe(dict(event, type='user_question', request_id='b'))
    assert len(feed.snapshot()['pending']) == 2
    assert 'private' not in json.dumps(feed.snapshot())
    feed.observe(dict(event, type='approval_resolved'))
    assert feed.snapshot()['pending'][0]['kind'] == 'user_question'
    feed.observe(dict(event, type='cancelled'))
    feed.observe(dict(event, type='tool_result', tool='memory', content={'target': 'knowledge', 'changed': False}))
    feed.observe(dict(event, type='response', session_id='evolution-job'))
    assert not feed.snapshot()['pending'] and not feed.snapshot()['latest']
    feed.observe(dict(event, type='workspace_files', files=['private']))
    feed.observe(dict(event, type='tool_result', tool='memory', content={'target': 'knowledge', 'changed': True}))
    feed.observe(dict(event, type='tool_result', tool='publish_app', content={'app': {'title': 'private'}}))
    feed.observe(dict(event, type='error', session_id='creation-project'))
    for i in range(150):
        feed.observe(dict(event, type='response', session_id=str(i), content='private'))
    feed.remove_session('149')
    assert len(feed.snapshot()['latest']) == 99
    assert {item['page'] for item in feed.snapshot()['latest']} == {'home', 'creation', 'workspace', 'materials', 'kkapps'}
    assert 'private' not in json.dumps(feed.snapshot())


@pytest.mark.skipif(os.environ.get('KKBOT_TEST_BROWSER') != '1', reason='requires Chrome')
def test_rail_activity(tmp_path):
    from playwright.async_api import async_playwright, expect

    class Model:
        async def stream(self, messages, tools, emit):
            if messages[-1]['role'] == 'user' and '申请授权' in messages[-1]['content']:
                return {'role': 'assistant', 'tool_calls': [{'id': 'a', 'type': 'function',
                        'function': {'name': 'bash', 'arguments': '{"command":"printf ok"}'}}]}
            if messages[-1]['role'] == 'user' and '请向我提问' in messages[-1]['content']:
                return {'role': 'assistant', 'tool_calls': [{'id': 'q', 'type': 'function',
                        'function': {'name': 'ask_user', 'arguments': '{"type":"text","question":"继续吗？"}'}}]}
            return {'role': 'assistant', 'content': 'done'}

    async def check():
        app, _ = server(tmp_path, Model())
        async with TestServer(app) as host, async_playwright() as driver:
            browser = await driver.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1360, 'height': 850})
                page.set_default_timeout(5000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                await page.goto(str(host.make_url('/')))
                jobs = page.locator('.rail-link[href="#schedules"]')
                home = page.locator('.rail-link[href="./"]')
                await jobs.wait_for()
                response = await page.request.post(str(host.make_url('/api/schedules')),
                                                   data={'next_at': time.time(), 'prompt': 'scheduled'})
                assert response.ok
                await expect(jobs).to_have_attribute('data-badge', 'update')
                await page.reload()
                await expect(jobs).to_have_attribute('data-badge', 'update')
                await jobs.click()
                await page.get_by_text('最近执行完成', exact=False).wait_for()
                await expect(jobs).not_to_have_attribute('data-badge', 'update')
                await page.fill('#prompt', '请向我提问')
                await page.click('#send')
                await expect(home).to_have_attribute('data-badge', 'action')
                await expect(home).to_have_attribute('data-count', '1')
                await home.click()
                await expect(home).to_have_attribute('data-badge', 'action')
                await jobs.click()
                await page.fill('textarea[name=answer]', 'yes')
                await page.click('[data-decision=allow]')
                await expect(home).to_have_attribute('data-badge', 'update')
                await home.click()
                await expect(home).not_to_have_attribute('data-badge', 'update')
                await page.reload()
                await page.get_by_text('done', exact=True).first.wait_for()
                assert not await page.locator('[data-badge]').count()
                await page.select_option('#execution-mode', 'ask', force=True)
                await page.fill('#prompt', '申请授权')
                await page.click('#send')
                await expect(home).to_have_attribute('title', '首页 · 等待授权')
                await page.click('[data-decision=deny]')
                await expect(home).not_to_have_attribute('data-badge', 'action')
                assert not errors
            finally:
                await browser.close()
    asyncio.run(check())
