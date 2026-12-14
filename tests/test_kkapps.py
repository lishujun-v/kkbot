import asyncio
import json
import os
import re

import pytest
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.kkapps.catalog import ManifestError, validate_app
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore
from tests.model_helpers import configure_model


def package_at(root, app_id='local.timer'):
    package = root / app_id
    web = package / 'web'
    web.mkdir(parents=True)
    (package / 'app.yaml').write_text(f'''manifest_version: 1
id: {app_id}
name: 测试计时器
version: 1.0.0
runtime: web-static
web:
  root: web
  entry: index.html
''', encoding='utf-8')
    (web / 'index.html').write_text('<button>Start</button>', encoding='utf-8')
    return package


@pytest.mark.parametrize(('change', 'reason'), [
    (lambda text: text + 'name: duplicate\n', '唯一'),
    (lambda text: text + 'author: unknown\n', '未知字段'),
    (lambda text: text.replace('index.html', '../index.html'), '点段'),
    (lambda text: text.replace('local.timer', 'local.other'), '同名'),
    (lambda text: text.replace('1.0.0', '1.0.0-01'), 'SemVer'),
    (lambda text: text.replace('manifest_version: 1', 'manifest_version: true'), '整数'),
])
def test_strict_contract(tmp_path, change, reason):
    package = package_at(tmp_path)
    manifest = package / 'app.yaml'
    manifest.write_text(change(manifest.read_text(encoding='utf-8')), encoding='utf-8')
    with pytest.raises(ManifestError, match=reason):
        validate_app(package)


def test_validate_accepts_current_package_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(package_at(tmp_path))
    assert validate_app('.').id == 'local.timer'


def test_catalog_rescans_and_isolates_untrusted_app_resources(tmp_path):
    asyncio.run(check_catalog(tmp_path))


async def check_catalog(tmp_path):
    paths = initialize(AppPaths(tmp_path / '.kkbot'), legacy_data=tmp_path / 'missing')
    app = create_app(store=SettingsStore(paths.settings), model_factory=None, agent_run=None, paths=paths)
    async with TestClient(TestServer(app, host='127.0.0.1')) as client:
        assert paths.apps.is_dir()
        assert await (await client.get('/api/kkapps')).json() == {'apps': [], 'issues': []}
        package = package_at(paths.apps)
        (package / 'web' / 'module.js').write_text('export const value = 1;')
        (package / 'web' / 'private').symlink_to(paths.settings)
        (package / 'web' / 'external').symlink_to(tmp_path, target_is_directory=True)
        (paths.apps / 'local.bad').mkdir()
        (paths.apps / 'local.link').symlink_to(package, target_is_directory=True)

        listing = await (await client.get('/api/kkapps')).json()
        assert [item['id'] for item in listing['apps']] == ['local.timer']
        assert [item['directory'] for item in listing['issues']] == ['local.bad', 'local.link']
        entry_url = listing['apps'][0]['entry_url']
        entry = await client.get(entry_url)
        assert entry.content_type == 'text/html'
        assert (await entry.text()).endswith('<button>Start</button>')
        csp = entry.headers['Content-Security-Policy']
        assert 'sandbox allow-scripts' in csp and 'allow-same-origin' not in csp
        assert "default-src 'none'" in csp
        assert 'connect-src ' + str(client.make_url('/kkapps-content/local.timer/web/')) in csp
        assert entry.headers['X-Content-Type-Options'] == 'nosniff'

        prefix = '/kkapps-content/local.timer/web/'
        preview_query = '?kkbot_preview=' + 'a' * 32
        preview = await client.get(entry_url + preview_query)
        assert preview.status == 200
        assert '/plugins/kkapps/frame-bridge.js' in await preview.text()
        assert 'allow-same-origin' not in preview.headers['Content-Security-Policy']
        assert (await client.get(entry_url + '?kkbot_preview=bad')).status == 404
        assert (await client.get(prefix + 'module.js' + preview_query)).status == 404
        module = await client.get(prefix + 'module.js', headers={'Origin': 'null'})
        assert module.status == 200
        assert module.headers['Access-Control-Allow-Origin'] == '*'
        assert module.content_type == 'text/javascript'
        assert (await client.get('/api/kkapps', headers={'Origin': 'null'})).status == 403
        assert (await client.get('/api/sessions', headers={'Origin': 'null'})).status == 403
        assert (await client.get(prefix + 'module.js', headers={'Origin': 'https://untrusted.example'})).status == 403
        for path in ('private', 'external/settings.yaml', '.env', '%2e%2e/app.yaml', 'app.yaml'):
            result = await client.get(URL(prefix + path, encoded=True))
            assert result.status == 404
        assert (await client.get('/kkapps-content/local.link/web/index.html')).status == 404

        package.rename(paths.apps / '.staged')
        assert (await client.get(entry_url)).status == 404
        assert (await (await client.get('/api/kkapps')).json())['apps'] == []


def test_storage_is_persistent_and_capability_is_bound_to_app(tmp_path):
    paths = initialize(AppPaths(tmp_path / '.kkbot'))
    paths.apps.mkdir()
    package_at(paths.apps)
    package_at(paths.apps, 'local.other')

    async def visit(write):
        app = create_app(store=SettingsStore(paths.settings), model_factory=None, agent_run=None, paths=paths)
        async with TestClient(TestServer(app, host='127.0.0.1')) as client:
            entry = '/kkapps-content/local.timer/web/index.html'
            headers = {'Origin': 'null'}

            async def config(url):
                response = await client.get(url, headers={'Sec-Fetch-Dest': 'iframe'})
                assert 'Access-Control-Allow-Origin' not in response.headers
                page = await response.text()
                return json.loads(re.search(r'<script type="application/json">(.*?)</script>', page).group(1))

            path, token, _, state = await config(entry)
            if write:
                assert state == {}
                other = '/kkapps-storage/local.other'
                body = json.dumps([token, 'set', 'notes', '</script>你好'])
                assert (await client.post(path, data=body)).status == 403
                assert (await client.post(other, data=body, headers=headers)).status == 403
                assert (await client.post(path, data=body, headers=headers)).status == 204
            else:
                assert state == {'notes': '</script>你好'}
                assert (await config('/kkapps-content/local.other/web/index.html'))[3] == {}
                assert (await config(entry + '?kkbot_preview=' + 'a' * 32))[3] == state
                for fetch_headers in (headers, {'Sec-Fetch-Dest': 'empty'}):
                    res = await client.get(entry, headers=fetch_headers)
                    assert await res.text() == '<button>Start</button>'
                assert (await client.post(path, data=json.dumps([token, 'clear', '', '']), headers=headers)).status == 204
                assert (await config(entry))[3] == {}

    asyncio.run(visit(True))
    asyncio.run(visit(False))


@pytest.mark.parametrize('mode', ['general', 'code'])
def test_create_app_skill_and_references_load_only_when_called(tmp_path, mode):
    asyncio.run(check_skill(tmp_path, mode))


async def check_skill(tmp_path, mode):
    class Model:
        def __init__(self):
            self.calls = 0

        async def complete(self, messages, tools):
            self.calls += 1
            system = messages[0]['content']
            assert '## 验证开发产物' not in system
            assert '# 创建 KKApps 应用' not in system
            assert '# KKApps 按需接入 Agent' not in system
            if self.calls == 1:
                assert {'list_skills', 'read_skill'} <= {tool['function']['name'] for tool in tools}
                return tool_call('list_skills', {}, 'catalog')
            result = json.loads(messages[-1]['content'])
            if self.calls == 2:
                definition = next(skill for skill in result['skills'] if skill['name'] == 'create_app')
                assert 'content' not in definition
                assert definition['source'] == 'project'
                assert '无需接入 KKBot Agent' in definition['description']
                return tool_call('read_skill', {'name': 'create_app'}, 'skill')
            if self.calls == 3:
                assert '# 创建 KKApps 应用' in result['content']
                assert '省略 Agent 面板、宿主桥接和相关清单配置' in result['content']
                assert '创作中心' in result['content']
                assert '## 验证开发产物' not in result['content']
                guide = next(tool['function'] for tool in tools if tool['function']['name'] == 'read_app_guide')
                assert set(guide['parameters']['properties']['topic']['enum']) == {'manifest', 'verification'}
                return tool_call('read_app_guide', {'topic': 'verification'}, 'guide')
            assert '## 验证开发产物' in result['content']
            assert 'kkbot app validate' in result['content']
            return {'role': 'assistant', 'content': 'ready'}

    def tool_call(name, args, call_id):
        return {'role': 'assistant', 'content': None, 'tool_calls': [{
            'id': call_id, 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(args)},
        }]}

    model = Model()
    state = await run_agent('创建一个 KKApps 写作台', model, Config(
        data_dir=tmp_path, workdir=tmp_path, task_mode=mode))
    assert state['status'] == 'completed'
    assert model.calls == 4


def test_publish_uses_authorization_and_keeps_previous_package(tmp_path):
    from kkbot.plugins.agent.tools.registry import ToolRegistry
    from kkbot.plugins.kkapps.authoring.publish import publish_app

    workspace = tmp_path / 'workspace'
    package = package_at(workspace)
    apps = tmp_path / 'apps'
    apps.mkdir()
    config = Config(workdir=workspace, apps_directory=apps, web_shell=True)
    registry = ToolRegistry(config)

    async def publish(**args):
        return await publish_app(config, **args)

    registry.register('publish_app', 'Publish a package', {'type': 'object'}, publish)

    def invoke(**args):
        return asyncio.run(registry.invoke('publish_app', json.dumps({'path': package.name, **args})))

    relative = package.name
    assert '安全模式' in invoke()['error']
    requested = []

    async def approve(*args):
        requested.append(args)
        return len(requested) > 1

    config.execution_mode = 'ask'
    config.approval = approve
    assert '未授权' in invoke()['error']
    assert not list(apps.iterdir())
    result = invoke()
    assert result['route'] == '/#kkapps/local.timer'
    assert validate_app(apps / relative).version == '1.0.0'
    manifest = package / 'app.yaml'
    manifest.write_text(manifest.read_text(encoding='utf-8').replace('1.0.0', '1.1.0'), encoding='utf-8')
    result = invoke(replace=True)
    assert validate_app(result['backup_path']).version == '1.0.0'
    assert validate_app(apps / relative).version == '1.1.0'
    assert len(requested) == 3


def test_preview_result_is_bound_to_connection_and_run(tmp_path):
    from kkbot.plugins.kkapps.catalog import AppCatalog
    from kkbot.plugins.kkapps.preview.main import PreviewBroker

    async def check():
        package = package_at(tmp_path)
        broker = PreviewBroker(AppCatalog(tmp_path))
        primary, secondary = object(), object()
        queue = asyncio.Queue()
        broker.attach('run', primary, queue.put_nowait)
        broker.attach('run', secondary, lambda _: pytest.fail('Preview dispatched twice'))
        task = asyncio.create_task(broker.request('run', package.name, [{'action': 'inspect'}], 'desktop'))
        request = await asyncio.wait_for(queue.get(), 2)
        request_id = request['request_id']
        broker.resolve(secondary, 'run', request_id, {'error': 'wrong connection'})
        broker.resolve(primary, 'another-run', request_id, {'error': 'wrong run'})
        broker.resolve(primary, 'run', request_id, {'steps': []})
        assert await task == {'steps': [], 'untrusted': True}
        assert not broker.pending

        task = asyncio.create_task(broker.request('run', package.name, [{'action': 'inspect'}], 'desktop'))
        await asyncio.wait_for(queue.get(), 2)
        broker.detach('run', primary)
        assert '页面已断开' in (await task)['error']

    asyncio.run(check())


def test_browser_tool_clicks_published_app_and_catches_broken_interaction(tmp_path):
    if os.environ.get('KKBOT_TEST_BROWSER') != '1':
        pytest.skip('Set KKBOT_TEST_BROWSER=1 with the browser-test dependency group')
    asyncio.run(check_browser_tool(tmp_path))


async def check_browser_tool(tmp_path):
    paths = initialize(AppPaths(tmp_path / '.kkbot'))
    package = package_at(paths.workspace)
    manifest = package / 'app.yaml'
    with manifest.open('a', encoding='utf-8') as stream:
        stream.write('description: 测试应用的说明\ncategory: 效率\n')
    (package / 'web' / 'index.html').write_text('''
        <input id="message"><button id="save">Save</button><p id="status">Pending</p>
        <script>document.querySelector('#status').textContent = localStorage.getItem('status') || 'Pending';</script>
        <script src="./main.js"></script>
    ''')
    (package / 'web' / 'main.js').write_text('''
        const save = document.querySelector('#save');
        save.addEventListener('pointerdown', () => { save.dataset.pressed = 'yes'; });
        save.addEventListener('click', () => {
            if (save.dataset.pressed === 'yes') {
                const value = document.querySelector('#message').value;
                localStorage.setItem('status', value);
                document.querySelector('#status').textContent = value;
            }
        });
    ''')
    steps = [
        {'action': 'fill', 'selector': '#message', 'value': 'Saved'},
        {'action': 'click', 'selector': '#save'},
        {'action': 'expect_text', 'selector': '#status', 'value': 'Saved'},
    ]

    class Model:
        calls = 0

        async def complete(self, messages, tools):
            self.calls += 1
            call = self.calls
            assert {'browser_use', 'publish_app'} <= {tool['function']['name'] for tool in tools}
            if call == 1:
                name, args = 'publish_app', {'path': package.name}
            elif call == 2:
                assert json.loads(messages[-1]['content'])['app']['id'] == package.name
                name, args = 'browser_use', {'app_id': package.name, 'steps': steps}
            elif call == 3:
                result = json.loads(messages[-1]['content'])
                assert 'error' not in result, result
                assert [step['passed'] for step in result['steps']] == [True, True, True]
                web = paths.apps / package.name / 'web'
                entry = web / 'index.html'
                entry.write_text(entry.read_text() + '<script>throw new Error("broken script")</script>')
                (web / 'main.js').write_text('throw new Error("external script");')
                failing_steps = [*steps[:2], {**steps[2], 'value': 'New value'}]
                name, args = 'browser_use', {'app_id': package.name, 'viewport': 'mobile', 'steps': failing_steps}
            else:
                result = json.loads(messages[-1]['content'])
                assert '第 3 步失败' in result['error'], result
                assert any('broken script' in error for error in result['app_errors']), result
                assert 'Script error.' in result['app_errors']  # Opaque-origin external scripts hide details.
                return {'role': 'assistant', 'content': 'verified'}
            return {'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': f'call-{call}', 'type': 'function',
                'function': {'name': name, 'arguments': json.dumps(args)},
            }]}

    store = SettingsStore(paths.settings)
    configure_model(store, {'provider': 'openai', 'model': 'test', 'api_key': 'test',
                            'base_url': 'http://127.0.0.1:1/v1'})
    model = Model()
    from playwright.async_api import async_playwright, expect

    app = create_app(store=store, model_factory=lambda _: model, agent_run=run_agent, paths=paths)
    async with TestClient(TestServer(app, host='127.0.0.1')) as client:
        async with async_playwright() as driver:
            browser = await driver.chromium.launch(channel='chrome', chromium_sandbox=True)
            try:
                page = await browser.new_page(viewport={'width': 1440, 'height': 900})
                await page.add_init_script('''
                    window.previewPointerStates = [];
                    new MutationObserver(records => {
                        for (const {target} of records) {
                            if (!target.matches('.kkapps-preview-pointer[data-phase]')) continue;
                            const style = getComputedStyle(target);
                            window.previewPointerStates.push({phase: target.dataset.phase,
                                transform: target.style.transform, duration: style.transitionDuration,
                                pointerEvents: style.pointerEvents});
                        }
                    }).observe(document, {subtree: true, attributes: true, attributeFilter: ['data-phase']});
                ''')
                await page.goto(str(client.make_url('/')))
                await expect(page.locator('#model-select')).not_to_have_value('')
                await page.locator('summary[aria-label="工具执行模式"]').click()
                await page.get_by_role('button', name='授权模式', exact=True).click()
                await page.locator('#prompt').fill('创建一个 KKApps 测试应用')
                await page.locator('#send').click()
                approval = page.get_by_role('button', name='允许本次执行')
                await expect(approval).to_be_visible()
                assert not (paths.apps / package.name).exists()
                await approval.click()
                await expect(approval).to_be_visible()
                assert (paths.apps / package.name).is_dir()
                await expect(page.locator('#task-artifacts iframe')).to_have_count(0)
                async with page.expect_response(lambda response: '/kkapps-storage/' in response.url) as persisted:
                    await approval.click()
                assert (await persisted.value).status == 204
                app_tab = page.locator('#task-artifacts').get_by_role('tab', name='测试计时器')
                await expect(app_tab).to_have_count(1)
                tab_id = await app_tab.get_attribute('id')
                frame = page.frame_locator('#task-artifacts iframe')
                await expect(frame.locator('#status')).to_have_text('Saved')
                assert await frame.locator('body').evaluate('() => self.origin') == 'null'
                await page.wait_for_function("window.previewPointerStates.at(-1)?.phase === 'click'")
                pointer_states = await page.evaluate('window.previewPointerStates')
                assert [state['phase'] for state in pointer_states] == ['move', 'press', 'click']
                assert len({state['transform'] for state in pointer_states}) == 1
                assert {state['duration'] for state in pointer_states} == {'0.22s'}
                assert {state['pointerEvents'] for state in pointer_states} == {'none'}
                await expect(approval).to_be_visible()
                pointer = page.locator('.kkapps-preview-pointer')
                await expect(pointer).to_be_visible()
                assert await pointer.get_attribute('data-phase') is None
                await pointer.evaluate("element => { window.firstPreviewPointer = element; }")
                gallery = await browser.new_page(viewport={'width': 420, 'height': 760})
                await gallery.goto(str(client.make_url('/')) + '#kkapps')
                timer = gallery.get_by_role('link', name='测试计时器')
                tooltip = gallery.locator('.kkapps-app-tooltip')
                await expect(timer).to_be_visible()
                await expect(timer).to_have_text('测试计时器')
                await expect(tooltip).to_be_hidden()
                assert await timer.evaluate('''icon => {
                    const bounds = icon.getBoundingClientRect();
                    const content = icon.closest('.kkapps-content').getBoundingClientRect();
                    return Math.abs(bounds.left + bounds.width / 2 - content.left - content.width / 2) < 1;
                }''')
                await timer.hover()
                await expect(tooltip).to_be_visible()
                await expect(tooltip).to_contain_text('测试应用的说明')
                await expect(tooltip).to_contain_text('效率 · 1.0.0')
                await gallery.keyboard.press('Escape')
                await expect(tooltip).to_be_hidden()
                for i in range(8):
                    candidate = package_at(paths.apps, f'local.extra-{i}')
                    candidate_manifest = candidate / 'app.yaml'
                    candidate_manifest.write_text(
                        candidate_manifest.read_text(encoding='utf-8').replace('测试计时器', f'应用 {i}'),
                        encoding='utf-8',
                    )
                await gallery.get_by_role('button', name='刷新').click()
                await expect(gallery.locator('.kkapps-app-tile')).to_have_count(9)
                assert await gallery.locator('.kkapps-grid').evaluate('''grid => {
                    const bounds = grid.getBoundingClientRect();
                    const icons = [...grid.children].map(icon => icon.getBoundingClientRect());
                    const lastRow = icons.filter(icon => icon.top === icons.at(-1).top);
                    const rowMidpoint = (lastRow[0].left + lastRow.at(-1).right) / 2;
                    return lastRow.length < icons.length && Math.abs(rowMidpoint - bounds.left - bounds.width / 2) < 1;
                }''')
                await gallery.keyboard.press('Tab')
                await expect(gallery.get_by_role('link', name='应用 0')).to_be_focused()
                await timer.focus()
                await expect(tooltip).to_be_visible()
                await timer.press('Enter')
                await expect(gallery.frame_locator('.kkapps-page iframe').locator('#status')).to_have_text('Saved')
                await gallery.reload()
                await expect(gallery.frame_locator('.kkapps-page iframe').locator('#status')).to_have_text('Saved')
                await page.emulate_media(reduced_motion='reduce')
                await approval.click()
                await expect(page.locator('#conversation').get_by_text('verified', exact=True)).to_be_visible(timeout=15000)
                await expect(app_tab).to_have_count(1)
                await expect(app_tab).to_have_attribute('id', tab_id)
                await expect(page.locator('#task-artifacts iframe')).to_have_count(1)
                await expect(page.locator('#task-artifacts iframe.kkapps-frame-mobile')).to_be_visible()
                await expect(pointer).to_be_visible()
                assert await pointer.get_attribute('data-phase') is None
                assert await pointer.evaluate('element => element === window.firstPreviewPointer')
                reduced_states = (await page.evaluate('window.previewPointerStates'))[3:]
                assert [state['phase'] for state in reduced_states] == ['move', 'press', 'click']
                assert all(float(state['duration'].removesuffix('s')) < 0.001 for state in reduced_states)
                assert model.calls == 4
            finally:
                await browser.close()
