import asyncio
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from aiohttp import ClientSession
from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.evolution.git import git
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore
from tests.model_helpers import configure_model

API = '/api/evolution'
SOURCE = Path(__file__).resolve().parents[1]


def source_repo(tmp_path):
    repo = tmp_path / 'repo'
    for name in ('kkbot', 'webui', 'data'):
        shutil.copytree(SOURCE / name, repo / name,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in ('pyproject.toml', 'uv.lock', '.gitignore'):
        shutil.copy2(SOURCE / name, repo / name)
    (repo / 'tests').mkdir()
    (repo / 'tests/test_launch.py').write_text("from kkbot.cli import main\ndef test_entry():\n    assert callable(main)\n")
    git(repo, 'init', '-b', 'main')
    git(repo, 'add', '.')
    git(repo, 'commit', '-m', 'Fixture base')
    return repo


def make_app(tmp_path, agent):
    paths = initialize(AppPaths(tmp_path / 'home'))
    settings = SettingsStore(paths.settings)
    configure_model(settings, {'provider': 'openai', 'model': 'test', 'api_key': 'private-model-key',
                               'base_url': 'http://127.0.0.1:1/v1'})
    class Planner:
        async def complete(self, messages, tools):
            assert not tools
            stage = messages[0]['content'].splitlines()[1:]
            instruction = '\n'.join(stage)
            if '选择材料' in instruction:
                result = {'paths': ['webui/index.html']}
            elif '拆解方向' in instruction:
                result = {'goals': [{'title': title, 'description': title, 'criteria': '页面可见'}
                                    for title in ('调整页面', '优化导航')]}
            else:
                result = {'design': '设计并验证首页行为', 'tests': ['tests/test_launch.py'], 'steps': [
                    {'action': 'click', 'selector': '[href="#evolution"]'},
                    {'action': 'expect_visible', 'selector': '.evolution-page .evolution-controls'}]}
            return {'content': json.dumps(result)}
    return create_app(store=settings, model_factory=lambda _: Planner(), agent_run=agent, paths=paths)


async def send(client, path='', data=None, method='POST'):
    async with client.request(method, API + path, **({'json': data if data is not None else {}} if method != 'GET' else {})) as response:
        body = await response.json()
        assert response.ok, body
        return body


async def wait_for(client, task, status):
    for _ in range(600):
        record = await send(client, '/' + task, method='GET')
        if record['task']['status'] == status:
            return record
        assert record['task']['status'] != 'failed', record['task']['message']
        await asyncio.sleep(.05)
    raise AssertionError(record)


async def approve_one(client, direction):
    record = await wait_for(client, direction, 'selecting')
    assert not record['attempts'] and not record['versions']
    first = record['goals'][0]['id']
    await send(client, '/' + direction + '/select_goals', {'ids': [first]})
    async with client.post(API + '/' + direction + '/select_goals', json={'ids': [first]}) as response:
        assert response.status == 400
    goals = (await send(client, '/' + direction, method='GET'))['goals']
    assert goals[1]['batch'] is None
    return goals[0]['batch']


def test_version_preview_rework_keep_and_revert(tmp_path, monkeypatch):
    repo = source_repo(tmp_path)
    opened = []
    monkeypatch.setattr('kkbot.plugins.evolution.preview.webbrowser.open_new_tab',
                        lambda url: opened.append(url) or True)

    async def agent(prompt, _model, config, observe=None, **_):
        assert config.task_mode == 'code'
        assert config.execution_mode == 'auto'
        assert config.workdir.resolve().is_relative_to(tmp_path.resolve() / 'home/workspace/evolution/checkouts')
        assert '## 自我进化代码改进要求' in prompt
        assert '禁止用临时补丁掩盖根因' in prompt
        code = '版本二' if '修正 V2' in prompt else '版本一'
        front = config.workdir / 'webui' / 'index.html'
        front.write_text(re.sub(r'<title>[^<]+', '<title>' + code, front.read_text(), count=1))
        observe({'type': 'code_command_evidence', 'command': 'check title', 'exit_code': 0})
        return {'status': 'completed', 'final_answer': code}

    async def check():
        async with TestClient(TestServer(make_app(tmp_path, agent))) as client:
            async with client.post('/api/projects', json={'path': str(repo)}) as response:
                assert response.status == 201
            entry = await send(client, data={'kind': 'code', 'title': '调整标题', 'prompt': '改标题',
                                             'criteria': '标题可见', 'directory': str(repo), 'execution_mode': 'safe'})
            key = entry['id']
            assert entry['execution_mode'] == 'auto'
            # Simulate a queued code task persisted by the old version.
            with closing(sqlite3.connect(tmp_path / 'home/workspace/evolution/queue.sqlite3')) as db, db:
                db.execute("UPDATE tasks SET execution_mode='safe' WHERE id=?", (key,))
            await send(client, '/preferences', {'enabled': True}, method='PUT')
            key = await approve_one(client, key)
            first = await wait_for(client, key, 'review')
            assert [(s['name'], s['status']) for s in first['stages']] == [
                ('设计方案','done'), ('代码开发','done'), ('代码测试','done'), ('浏览器实测','done')]
            run = first['attempts'][0]['id']
            events = await send(client, '/' + key + '/attempts/' + run, method='GET')
            assert events['events'][0]['execution_mode'] == 'auto'
            assert git(repo, 'rev-parse', 'HEAD') == entry['base']
            assert len(first['versions']) == 1
            first_sha = first['versions'][0]['commit']
            assert '版本一' in (await send(client, '/' + key + '/versions/1/diff', method='GET'))['diff']
            previous = await send(client, '/indicator', method='GET')
            first_trial = await send(client, '/' + key + '/versions/1/preview')

            await send(client, '/' + key + '/versions/1/rework', {'feedback': '修正 V2'})
            second = await wait_for(client, key, 'review')
            assert second['versions'][0]['parent'] == 1
            latest = await send(client, '/indicator', method='GET')
            assert latest['attention'] == previous['attention']
            assert set(latest['updates']) - set(previous['updates'])
            second_trial = await send(client, '/' + key + '/versions/2/preview')
            assert first_trial['url'] != second_trial['url']
            assert opened == [first_trial['url'], second_trial['url']]
            async with ClientSession() as http:
                for url, text in zip(opened, ('版本一', '版本二')):
                    async with http.get(url) as response:
                        assert response.status == 200
                        assert '<title>' + text in await response.text()
                    async with http.get(url + 'api/profiles') as response:
                        assert 'private-model-key' not in await response.text()
                    async with http.get(url + 'api/evolution/indicator') as response:
                        assert (await response.json())['preview'] is True

            rejected = await send(client, '/' + key + '/versions/2/reject')
            assert rejected == {}
            assert git(repo, 'rev-parse', 'HEAD') == entry['base']
            assert git(repo, 'rev-parse', 'refs/kkbot/evolution/' + key + '/v1') == first_sha
            notes = repo / 'personal-notes.txt'
            notes.write_text('保留工作中的内容')
            accepted = await send(client, '/' + key + '/versions/1/accept')
            assert accepted == await send(client, '/' + key + '/versions/1/accept')
            assert git(repo, 'rev-parse', 'HEAD') == accepted['commit']
            assert '版本一' in (repo / 'webui' / 'index.html').read_text()
            assert notes.read_text() == '保留工作中的内容'
            revert = await send(client, '/' + key + '/versions/1/revert')
            assert revert['commit'] != accepted['commit']
            assert '<title>kkbot 个人智能体' in (repo / 'webui' / 'index.html').read_text()

    asyncio.run(check())


def test_queue_reorders_pauses_and_yields_while_waiting(tmp_path):
    visited = []

    async def agent(prompt, _model, config, **_):
        assert config.task_mode == 'general'
        assert '## 自我进化代码改进要求' not in prompt
        title = prompt.splitlines()[0]
        assert config.execution_mode == ('ask' if title == 'C' else 'safe')
        visited.append(title)
        if title == 'A':
            await config.ask_user({'type': 'text', 'question': '继续吗？'})
        return {'status': 'completed', 'final_answer': '完成'}

    async def check():
        async with TestClient(TestServer(make_app(tmp_path, agent))) as client:
            a, b, c = [await send(client, data={'title': title, 'prompt': title, 'criteria': title,
                                               'execution_mode': 'ask' if title == 'C' else 'safe'})
                       for title in ('A', 'B', 'C')]
            await send(client, '/order', {'ids': [a['id'], c['id'], b['id']]}, method='PUT')
            await send(client, '/preferences', {'enabled': True, 'paused': True}, method='PUT')
            assert not visited
            await send(client, '/' + a['id'] + '/run')
            await wait_for(client, a['id'], 'waiting')
            await send(client, '/preferences', {'paused': False}, method='PUT')
            await wait_for(client, c['id'], 'done')
            await wait_for(client, b['id'], 'done')
            assert visited == ['A', 'C', 'B']
            waiting = await send(client, '/' + a['id'], method='GET')
            await send(client, '/' + a['id'] + '/answer', {'request_id': waiting['pending']['request_id'], 'answer': '继续'})
            complete = await wait_for(client, a['id'], 'done')
            run = complete['attempts'][0]['id']
            output = await send(client, '/' + a['id'] + '/attempts/' + run, method='GET')
            assert [event['type'] for event in output['events'] if event['type'] != 'workspace_files'] == [
                'started', 'user_question', 'user_question_resolved', 'response']

    asyncio.run(check())


def test_browser_queue_and_review(tmp_path, monkeypatch):
    if os.environ.get('KKBOT_TEST_BROWSER') != '1':
        pytest.skip('Set KKBOT_TEST_BROWSER=1 for the Chrome integration test')
    from playwright.async_api import async_playwright, expect

    repo = source_repo(tmp_path)
    opened = []
    monkeypatch.setattr('kkbot.plugins.evolution.preview.webbrowser.open_new_tab',
                        lambda url: opened.append(url) or True)

    async def agent(prompt, _model, config, observe=None, **_):
        front = config.workdir / 'webui' / 'index.html'
        front.write_text(re.sub(r'<title>[^<]+', '<title>试用验收版本', front.read_text(), count=1))
        verification = await config.evolution.validate(config.run_id, [
            {'action': 'expect_visible', 'selector': '[href="#evolution"]'},
        ])
        assert verification['ok'], verification
        observe({'type': 'tool_result', 'tool': 'evolution_validate', 'content': verification})
        observe({'type': 'code_command_evidence', 'command': 'validate title', 'exit_code': 0})
        return {'status': 'completed', 'final_answer': '固定设置页字号'}

    async def check():
        async with TestClient(TestServer(make_app(tmp_path, agent))) as client, async_playwright() as playwright:
            async with client.post('/api/projects', json={'path': str(repo)}) as response:
                assert response.ok
            browser = await playwright.chromium.launch(channel=os.environ.get('KKBOT_BROWSER_CHANNEL') or None)
            try:
                page = await browser.new_page(viewport={'width': 1440, 'height': 950}, color_scheme='light')
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                await page.goto(str(client.make_url('/')))
                await page.get_by_role('link', name='自我进化').click()
                await expect(page.get_by_role('link', name='自我进化')).to_have_attribute('aria-current', 'page')
                await page.get_by_role('button', name='新建任务').click()
                await expect(page.get_by_text('先分析方向，由你勾选具体目标后，再进入设计、开发和测试。')).to_be_visible()
                await page.get_by_label('任务名称').fill('调整设置页')
                await page.get_by_role('dialog').get_by_label('工作目录').select_option(str(repo))
                await page.get_by_label('任务说明').fill('固定字号')
                await page.get_by_label('验收标准').fill('视图字号一致')
                await page.get_by_role('button', name='加入队列').click()
                auto = page.get_by_role('switch', name='自动执行')
                await expect(auto).not_to_be_checked()
                await auto.click()
                await expect(auto).to_be_checked()
                await page.get_by_role('button', name='全选待优化目标').wait_for()
                other = await browser.new_page()
                await other.goto(str(client.make_url('/')))
                link = other.locator('.rail-link[href="#evolution"]')
                await expect(link).to_have_attribute('data-badge', 'update')
                assert await link.evaluate("el => getComputedStyle(el, '::after').content") == '""'
                await link.click()
                await other.locator('.evolution-queue-entry', has_text='调整设置页').wait_for()
                await expect(link).not_to_have_class(re.compile('has-rail-badge'))
                await other.locator('.rail-link[href="./"]').click()
                async with other.expect_response('**/api/evolution/indicator'):
                    await other.reload()
                await other.wait_for_load_state('networkidle')
                await expect(link).not_to_have_class(re.compile('has-rail-badge'))
                await other.close()
                await page.get_by_role('button', name='全选待优化目标').click()
                await page.get_by_role('button', name='所选目标加入队列').click()
                await page.get_by_role('button', name='调整页面 · 查看执行').click()
                await expect(page.get_by_text('待验收', exact=True).first).to_be_visible(timeout=30000)
                await auto.click()
                await expect(auto).not_to_be_checked()
                assert (await send(client, method='GET'))['preferences'] == {'enabled': False, 'paused': False}
                await page.get_by_role('tab', name='执行轨迹').click()
                await expect(page.get_by_text('命令验证', exact=True)).to_be_visible()
                await page.get_by_role('tab', name='版本', exact=True).click()
                await expect(page.get_by_text('V1 · 版本详情', exact=True)).to_be_visible()
                screenshot = page.get_by_role('link', name='截图', exact=True)
                await expect(screenshot).to_be_visible()
                async with client.get(await screenshot.get_attribute('href')) as response:
                    assert response.content_type == 'image/png'
                    assert (await response.read()).startswith(b'\x89PNG')
                await page.screenshot(path=str(tmp_path / 'evolution-desktop.png'))
                await page.get_by_role('button', name='试用此版本').click()
                await expect(page.get_by_text('已在本地浏览器打开 V1')).to_be_visible(timeout=15000)
                assert opened and await page.get_by_role('link', name='打开试用链接').get_attribute('href') == opened[0]
                trial = await browser.new_page()
                await trial.goto(opened[0])
                await expect(trial).to_have_title(re.compile('试用'))
                await trial.close()

                await page.emulate_media(color_scheme='dark')
                await page.locator('html[data-theme=dark]').wait_for(state='attached')
                assert await page.locator('.evolution-page').evaluate(
                    "node => getComputedStyle(node).color === getComputedStyle(node.closest('.workspace')).color")
                await page.set_viewport_size({'width': 390, 'height': 780})
                await page.get_by_role('button', name='返回队列').click()
                await page.get_by_role('button', name=re.compile('调整页面 等 2 项')).click()
                await page.get_by_role('tab', name='版本', exact=True).click()
                await expect(page.get_by_role('button', name='保留并提交')).to_be_visible()
                assert await page.evaluate('document.documentElement.scrollWidth === innerWidth')
                await page.screenshot(path=str(tmp_path / 'evolution-mobile-dark.png'))
                assert not errors
            finally:
                await browser.close()

    asyncio.run(check())


def test_target_updates_create_a_new_review_candidate(tmp_path):
    repo = source_repo(tmp_path)

    async def agent(_prompt, _model, config, **_):
        (config.workdir / 'new-feature.txt').write_text('候选改动')
        return {'status': 'completed', 'final_answer': '新增功能文件'}

    async def check():
        async with TestClient(TestServer(make_app(tmp_path, agent))) as client:
            async with client.post('/api/projects', json={'path': str(repo)}) as response:
                assert response.ok
            task = await send(client, data={'kind': 'code', 'title': '功能', 'prompt': '添加文件',
                                             'criteria': '文件存在', 'directory': str(repo)})
            target = '/' + task['id']
            await send(client, target + '/run')
            key = await approve_one(client, task['id'])
            target = '/' + key
            await send(client, target + '/run')
            await wait_for(client, key, 'review')
            (repo / 'independent.txt').write_text('已有工作')
            git(repo, 'add', 'independent.txt')
            git(repo, 'commit', '-m', 'Unrelated change')
            current = git(repo, 'rev-parse', 'HEAD')
            review = await send(client, target + '/versions/1/accept')
            assert review == {'review': 2}
            assert review == await send(client, target + '/versions/1/accept')
            detail = await send(client, target, method='GET')
            assert '已通过独立实例启动检查' in detail['versions'][0]['summary']
            assert git(repo, 'rev-parse', 'HEAD') == current
            accepted = await send(client, target + '/versions/2/accept')
            assert git(repo, 'rev-parse', 'HEAD') == accepted['commit']
            assert (repo / 'independent.txt').read_text() == '已有工作'
            assert (repo / 'new-feature.txt').read_text() == '候选改动'

    asyncio.run(check())


def test_failed_verification_preserves_attempt_and_requires_new_verified_candidate(tmp_path):
    repo = source_repo(tmp_path)
    attempts = []

    async def agent(prompt, _model, config, **_):
        test = config.workdir / 'tests/test_launch.py'
        attempts.append(prompt)
        if len(attempts) == 1:
            test.write_text('def test_entry():\n    assert False, "regression"\n')
        else:
            test.write_text('from kkbot.cli import main\ndef test_entry():\n    assert callable(main) and main.__name__ == "main"\n')
        return {'status': 'completed', 'final_answer': '更新入口验证'}

    async def check():
        async with TestClient(TestServer(make_app(tmp_path, agent))) as client:
            await client.post('/api/projects', json={'path': str(repo)})
            direction = await send(client, data={'title': '入口', 'prompt': '验证入口', 'kind': 'code', 'directory': str(repo)})
            await send(client, '/' + direction['id'] + '/run')
            key = await approve_one(client, direction['id'])
            assert not attempts
            await send(client, '/' + key + '/run')
            failed = await wait_for(client, key, 'failed')
            assert failed['versions'] == []
            assert failed['stages'][-1]['name'] == '代码测试'
            assert 'regression' in failed['stages'][-1]['content']
            assert git(repo, 'rev-parse', 'HEAD') == direction['base']
            await send(client, '/' + key + '/retry')
            await send(client, '/' + key + '/run')
            review = await wait_for(client, key, 'review')
            assert len(review['versions']) == 1
            assert 'regression' in attempts[1]
            assert [s['status'] for s in review['stages'] if s['name'] == '代码测试'] == ['done', 'failed']

    asyncio.run(check())


def test_automatic_worker_prefers_batches_from_same_direction(tmp_path, monkeypatch):
    repo = source_repo(tmp_path)
    visited = []

    async def agent(prompt, _model, config, **_):
        visited.append(prompt.splitlines()[0])
        (config.workdir / 'change.txt').write_text(prompt.splitlines()[0])
        return {'status': 'completed', 'final_answer': '已完成'}

    async def test_commit(*args):
        return '1 passed'

    async def browser_check(self, task, version, steps, evidence):
        evidence.touch()
        return {'ok': True, 'checks': steps}

    monkeypatch.setattr('kkbot.plugins.evolution.preview.Previews.test_commit', test_commit)
    monkeypatch.setattr('kkbot.plugins.evolution.preview.Previews.validate', browser_check)

    async def check():
        async with TestClient(TestServer(make_app(tmp_path, agent))) as client:
            await client.post('/api/projects', json={'path': str(repo)})
            directions = []
            for title in ['方向 A', '方向 B']:
                item = await send(client, data={'title': title, 'prompt': title, 'kind': 'code', 'directory': str(repo)})
                await send(client, '/' + item['id'] + '/run')
                directions.append(await wait_for(client, item['id'], 'selecting'))
            batches = []
            for record, idx in [(directions[0], 0), (directions[1], 0), (directions[0], 1)]:
                key = record['task']['id']
                await send(client, '/' + key + '/select_goals', {'ids': [record['goals'][idx]['id']]})
                batch = (await send(client, '/' + key, method='GET'))['goals'][idx]['batch']
                batches.append(batch)
            await send(client, '/preferences', {'enabled': True}, method='PUT')
            for key in batches:
                await wait_for(client, key, 'review')
            assert visited == ['调整页面', '优化导航', '调整页面']

    asyncio.run(check())
