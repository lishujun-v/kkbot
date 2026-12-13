import asyncio
import json
import os
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore
from tests.model_helpers import configure_model
from tests.test_kkapps import package_at


def server(tmp_path, model):
    paths = initialize(AppPaths(tmp_path / 'home'))
    store = SettingsStore(paths.settings)
    configure_model(store, {'provider': 'openai', 'model': 'test', 'api_key': 'test',
                            'base_url': 'http://127.0.0.1:1/v1'})
    (paths.data / 'system_prompt.md').write_text('Private global prompt', encoding='utf-8')
    app = create_app(store=store, model_factory=lambda _: model, agent_run=run_agent, paths=paths)
    return app, paths


def test_project_revision_context_and_full_agent(tmp_path):
    class Model:
        async def stream(self, messages, tools, emit):
            assert 'Private global prompt' in messages[0]['content']
            assert {'ask_user', 'bash', 'subagent'} <= {tool['function']['name'] for tool in tools}
            if messages[-1]['role'] == 'tool':
                return {'role': 'assistant', 'content': json.loads(messages[-1]['content'])['answer']}
            assert '可折叠铰链' in messages[-1]['content']
            assert '"笔划数":1' in messages[-1]['content']
            assert 'creation-sketch.png' in messages[-1]['content']
            return {'role': 'assistant', 'tool_calls': [{'id': 'q', 'type': 'function',
                    'function': {'name': 'ask_user', 'arguments': '{"type":"text","question":"哪个章节？"}'}}]}

    async def check():
        app, paths = server(tmp_path, Model())
        package = package_at(paths.apps, 'local.legacy')
        with (package / 'app.yaml').open('a') as stream:
            stream.write('agent: {protocol_version: 1, capabilities: [context.read]}\n')
        async with TestClient(TestServer(app)) as client:
            assert (await client.get('/api/creation', headers={'Origin': 'null'})).status == 403
            assert (await client.get('/plugins/creation/style.css')).content_type == 'text/css'
            listing = await (await client.get('/api/creation')).json()
            assert set(listing['templates']) == {'blank', 'image', 'music', 'patent'}
            response = await client.post('/api/creation', json={'template': 'patent', 'title': '铰链'})
            assert response.status == 201
            project = await response.json()
            route = '/api/creation/' + project['id']
            payload = {'title': project['title'], 'notes': ['', '可折叠铰链', ''],
                       'strokes': [{'width': 4, 'color': '#22252c', 'points': [[10, 20], [50, 70]]}],
                       'revision': project['revision']}
            updated = await (await client.put(route, json=payload)).json()
            assert (await client.put(route, json=payload)).status == 409
            assert (await (await client.get(route)).json())['strokes'] == payload['strokes']
            sketch = paths.workspace / 'uploads' / ('a' * 32) / 'creation-sketch.png'
            sketch.parent.mkdir(parents=True)
            sketch.touch()
            origin = str(client.make_url('/').origin())
            async with client.ws_connect('/api/ws', origin=origin) as ws:
                run = {'type': 'run', 'run_id': 'project-run', 'session_id': project['session_id'],
                       'prompt': '帮我修改', 'execution_mode': 'ask',
                       'creation': {'id': project['id'], 'revision': 1, 'sketch': str(sketch)}}
                await ws.send_json(run)
                assert '已更新' in (await asyncio.wait_for(ws.receive_json(), 5))['message']
                run['creation']['revision'] = updated['revision']
                await ws.send_json({**run, 'session_id': 'other-session'})
                assert '不匹配' in (await asyncio.wait_for(ws.receive_json(), 5))['message']
                await ws.send_json(run)
                interactions = []
                while True:
                    event = await asyncio.wait_for(ws.receive_json(), 5)
                    kind = event.get('type')
                    if kind in ('approval_request', 'user_question'):
                        interactions.append(kind)
                        control = ({'type': 'approval_decision', 'approved': True} if kind == 'approval_request'
                                   else {'type': 'user_answer', 'answer': '背景技术'})
                        await ws.send_json({**control, 'run_id': run['run_id'], 'request_id': event['request_id']})
                    if kind in ('error', 'response'):
                        assert event.get('content') == '背景技术', event
                        break
                assert interactions == ['approval_request', 'user_question']
            session = await (await client.get('/api/sessions/' + project['session_id'])).json()
            assert session['runs'][0]['prompt'] == '帮我修改'
            assert Path(session['runs'][0]['workdir']) == paths.workspace.resolve() / 'creation' / project['id']

            apps = await (await client.get('/api/kkapps')).json()
            assert 'agent' not in apps['apps'][0]
            entry = await client.get(apps['apps'][0]['entry_url'])
            assert 'agent-sdk.js' not in await entry.text()
            assert (await client.post('/api/kkapps/local.legacy/agent', json={})).status in (404, 405)

    asyncio.run(check())


def test_browser_creation_flow(tmp_path):
    if os.environ.get('KKBOT_TEST_BROWSER') != '1':
        pytest.skip('Set KKBOT_TEST_BROWSER=1 to run the Chromium integration test')
    from playwright.async_api import async_playwright

    class Model:
        async def stream(self, messages, tools, emit):
            assert '刚写下的视觉构想' in messages[-1]['content']
            assert 'creation-sketch.png' in messages[-1]['content']
            directory, = (self.workspace / 'creation').iterdir()
            (directory / '海报草案.txt').write_text('视觉建议', encoding='utf-8')
            emit('content', '视觉建议')
            return {'role': 'assistant', 'content': '视觉建议'}

    async def check():
        model = Model()
        app, paths = server(tmp_path, model)
        model.workspace = paths.workspace
        async with TestClient(TestServer(app)) as client, async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1280, 'height': 850}, color_scheme='light')
                await page.goto(str(client.make_url('/')))
                await page.get_by_role('link', name='创作中心').click()
                await page.get_by_role('button', name='新建项目', exact=True).click()
                name = page.get_by_label('项目名称', exact=True)
                palette = "node => [getComputedStyle(node).color, getComputedStyle(node).backgroundColor]"
                assert await name.evaluate(palette) == ['rgb(34, 34, 34)', 'rgb(255, 255, 255)']
                await page.emulate_media(color_scheme='dark')
                await page.locator('html[data-theme=dark]').wait_for(state='attached')
                assert await name.evaluate(palette) == ['rgb(238, 238, 238)', 'rgb(36, 36, 36)']
                await page.get_by_text('图片', exact=True).click()
                await name.fill('海报')
                await page.get_by_role('button', name='创建项目').click()
                note = page.get_by_label('画面构想')
                assert await note.evaluate(palette) == ['rgb(238, 238, 238)', 'rgb(36, 36, 36)']
                await note.fill('刚写下的视觉构想')
                canvas = page.locator('canvas.creation-canvas')
                await canvas.scroll_into_view_if_needed()
                box = await canvas.bounding_box()
                await page.mouse.move(box['x'] + 20, box['y'] + 20)
                await page.mouse.down()
                await page.mouse.move(box['x'] + 80, box['y'] + 75, steps=5)
                await page.mouse.up()
                await page.get_by_label('发给 kkbot 的问题').fill('帮我完善')
                await page.get_by_role('button', name='发送', exact=True).click()
                await page.get_by_role('button', name='加入笔记').click()
                async with page.expect_download() as download:
                    await page.get_by_role('link', name='海报草案.txt').click()
                assert (await download.value).suggested_filename == '海报草案.txt'
                await page.get_by_text('已保存', exact=True).wait_for()
                await page.reload()
                await page.get_by_role('button', name='加入笔记').wait_for()
                assert '视觉建议' in await page.get_by_label('画面构想').input_value()
                assert await canvas.evaluate('''canvas => {
                    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
                    return pixels.some((value, index) => index % 4 === 0 && value < 100);
                }''')
                assert await page.locator('.creation-workspace').evaluate("node => getComputedStyle(node).display") == 'grid'
                assert await page.locator('.creation-agent').evaluate(palette) == ['rgb(238, 238, 238)', 'rgb(36, 36, 36)']
                assert await page.locator('.creation-answer').evaluate("node => getComputedStyle(node).color") == 'rgb(238, 238, 238)'
                await page.screenshot(path=str(tmp_path / 'creation-desktop.png'))
                await page.emulate_media(color_scheme='light')
                await page.locator('html[data-theme=light]').wait_for(state='attached')
                await page.set_viewport_size({'width': 390, 'height': 760})
                await page.get_by_role('button', name='Agent', exact=True).click()
                prompt = page.get_by_label('发给 kkbot 的问题')
                assert await prompt.evaluate(palette) == ['rgb(34, 34, 34)', 'rgb(255, 255, 255)']
                assert await page.evaluate('document.documentElement.scrollWidth === innerWidth')
                await page.screenshot(path=str(tmp_path / 'creation-mobile.png'))
            finally:
                await browser.close()

    asyncio.run(check())
