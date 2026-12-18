import asyncio
import os

import pytest
from aiohttp.test_utils import TestServer

from tests.test_creation import server


@pytest.mark.skipif(os.environ.get('KKBOT_TEST_BROWSER') != '1', reason='requires Chrome')
def test_lazy_navigation_and_windowed_chat(tmp_path):
    from playwright.async_api import async_playwright

    async def check():
        app, _ = server(tmp_path, None)
        async with TestServer(app) as host, async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1280, 'height': 850})
                page.set_default_timeout(5000)
                errors, urls = [], []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.on('request', lambda req: urls.append(req.url))
                runs = [{'id': str(i), 'prompt': f'turn {i}', 'status': 'completed', 'events': [
                    {'type': 'response', 'content': 'variable height ' * (1 + i % 40)}]} for i in range(500)]
                await page.route('**/api/sessions/large*', lambda r: r.fulfill(json={'id': 'large', 'runs': runs}))
                await page.add_init_script("sessionStorage.setItem('kkbot.chat.session','large')")
                await page.goto(str(host.make_url('/')))
                await page.get_by_text('turn 499', exact=True).wait_for()
                pages = ['materials', 'schedules', 'creation', 'discussion', 'kkapps']
                assert not any(url.endswith(f'/plugins/{key}/main.js') for key in pages for url in urls)
                assert not any(url.endswith('/plugins/creation/style.css') for url in urls)
                assert await page.locator('.rail-link[href="#plugins"],.rail-link[href="#evolution"],#plugins-page').count() == 0
                assert not any('/plugins/evolution/' in u or '/api/evolution' in u for u in urls)
                count = await page.locator('.message.user').count()
                print('Visible turns on open', count)
                assert 0 < count < 32
                for fraction in [0, .5, 1, 0, 1]:
                    await page.eval_on_selector('#conversation', '(el,f)=>el.scrollTop=f*el.scrollHeight', fraction)
                    if fraction != .5:
                        await page.get_by_text('turn 0' if fraction == 0 else 'turn 499', exact=True).wait_for()
                    await page.wait_for_timeout(120)
                    assert await page.locator('.message.user').count() < 32
                    assert await page.evaluate("""()=>[...document.querySelectorAll('.message')].some(m=>{
                      const r=m.getBoundingClientRect(), v=document.querySelector('#conversation').getBoundingClientRect();
                      return r.top<v.bottom && r.bottom>v.top;
                    })""")
                for key in pages + ['materials']:
                    await page.locator(f'.rail-link[href="#{key}"]').click()
                    await page.locator('.navigation-page:not([hidden]):not([role=status])').first.wait_for()
                for key in pages:
                    assert sum(url.endswith(f'/plugins/{key}/main.js') for url in urls) == 1
                await page.locator('.rail-link[href="./"]').click()
                await page.get_by_text('turn 499', exact=True).wait_for()
                assert not errors
            finally:
                await browser.close()
    asyncio.run(check())
