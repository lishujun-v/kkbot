import asyncio
import json
from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.agent.context import estimate_tokens
from kkbot.plugins.model import ModelOutputLimitError
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.session import SessionStore
from kkbot.plugins.sessions.commands.compact import summarize_earlier
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore
from tests.model_helpers import configure_model


def test_compact_uses_persisted_checkpoint_and_serializes_runs(tmp_path):
    asyncio.run(exercise_session_commands(tmp_path))


async def exercise_session_commands(tmp_path):
    paths = initialize(AppPaths(tmp_path / '.kkbot'), legacy_data=tmp_path / 'missing')
    settings = SettingsStore(paths.settings)
    profile = configure_model(settings, {'provider': 'openai', 'model': 'test',
                                         'base_url': 'http://local/v1', 'api_key': 'test'})['profiles'][0]
    settings.save_profile({'id': profile['id'], 'provider_id': profile['provider_id'], 'model': profile['model'],
                           'max_tokens': 110720, 'thinking_token_budget': 4096})
    sessions = SessionStore(paths.workspace)
    project = sessions.add_project(str(tmp_path))
    session = sessions.create_session(project['id'])
    session_id = session['id']
    old = 'Keep the deployment decision. ' * 600
    for run, prompt, answer in [('first', old, 'Use the staging environment.'),
                                ('latest', 'Latest question', 'Latest answer')]:
        sessions.start(session_id, run, prompt, None, str(paths.workspace))
        sessions.event(run, {'type': 'response', 'content': answer})

    summary_started, finish_summary = asyncio.Event(), asyncio.Event()
    fragments, contexts = [], []
    fail_summary = True

    class Model:
        def __init__(self, selected):
            self.max_tokens = selected.get('max_tokens')
            self.thinking_budget = selected.get('thinking_token_budget')

        async def complete(self, messages, tools):
            assert tools == []
            assert self.thinking_budget == 500
            if fail_summary:
                raise ModelOutputLimitError(reasoning_reported=True)
            fragments.append((self.max_tokens, json.loads(messages[-1]['content'])))
            if self.max_tokens < 4096:
                raise ModelOutputLimitError(reasoning_reported=True, output_tokens=self.max_tokens)
            summary_started.set()
            await finish_summary.wait()
            return {'content': 'Deploy to staging.'}

    async def agent(prompt, model, config, *, observe, history):
        contexts.append(history)
        return {'status': 'completed', 'final_answer': 'Done.'}

    app = create_app(store=settings, model_factory=Model, agent_run=agent,
                     paths=paths, session_factory=lambda _: sessions)
    async with TestClient(TestServer(app, host='127.0.0.1')) as client:
        async def command(name, *, stream=False):
            return await client.post('/api/session-commands/' + name, json={'session_id': session_id},
                                     headers={'Accept': 'application/x-ndjson'} if stream else None)

        _, original_history = sessions.compaction_source(session_id)
        failed = await command('compact')
        assert failed.status == 502
        assert '生成摘要正文前已耗尽输出预算' in (await failed.json())['error']
        assert sessions.compaction_source(session_id)[1] == original_history
        fail_summary = False

        http = await client.post('/api/run', json={'prompt': '/clear'})
        assert http.status == 400
        async with await client.ws_connect('/api/ws') as socket:
            await socket.send_json({'type': 'run', 'run_id': 'slash', 'session_id': session_id,
                                    'prompt': ' ／ＣＯＭＰＡＣＴ  extra '})
            rejected = await asyncio.wait_for(socket.receive_json(), 3)
            assert rejected['type'] == 'error' and '会话命令' in rejected['message']
            assert [run['id'] for run in sessions.get(session_id)['runs']] == ['first', 'latest']

            response = await command('compact', stream=True)
            assert response.content_type == 'application/x-ndjson'

            async def read_frame():
                line = await asyncio.wait_for(response.content.readline(), 3)
                return json.loads(line)

            try:
                assert await read_frame() == {'type': 'progress', 'phase': 'preparing'}
                assert await read_frame() == {'type': 'progress', 'phase': 'summarizing', 'completed': 0, 'total': 1}
                assert await read_frame() == {'type': 'progress', 'phase': 'retrying', 'completed': 0, 'total': 1}
                await asyncio.wait_for(summary_started.wait(), 3)
                assert (await command('clear')).status == 409
                await socket.send_json({'type': 'run', 'run_id': 'next', 'session_id': session_id, 'prompt': 'Continue'})
                queued = await asyncio.wait_for(socket.receive_json(), 3)
                assert queued['type'] == 'queued'
                assert not contexts
            finally:
                finish_summary.set()
            assert await read_frame() == {'type': 'progress', 'phase': 'summarizing', 'completed': 1, 'total': 1}
            assert await read_frame() == {'type': 'progress', 'phase': 'saving'}
            stats = await read_frame()
            assert stats['type'] == 'result'
            assert stats['after_tokens'] < stats['before_tokens']
            # The streamed result frame carries the post-compaction estimate so the WebUI can
            # refresh the context meter before the next model call reports real usage.
            assert stats['context_estimate']['tokens'] == stats['after_tokens']
            assert sessions.get(session_id)['context_estimate'] == stats['context_estimate']
            while True:
                event = await asyncio.wait_for(socket.receive_json(), 3)
                if event['type'] in ('response', 'error'):
                    assert event['type'] == 'response', event
                    break
            assert [budget for budget, _ in fragments] == [3572, 6144]
            assert fragments[0][1] == fragments[1][1]
            assert 'Deploy to staging.' in contexts[0][0]['content']
            assert contexts[0][-2:] == [{'role': 'user', 'content': 'Latest question'},
                                         {'role': 'assistant', 'content': 'Latest answer'}]
        assert sessions.get(session_id)['runs'][0]['prompt'] == old
        assert settings.load()['thinking_token_budget'] == 4096
        created = await command('new')
        assert created.status == 201
        new = (await created.json())['session']
        assert new['project_id'] == project['id'] and new['id'] != session_id and new['runs'] == []
        assert len(sessions.get(session_id)['runs']) == 3

    store = SessionStore(paths.workspace)
    try:
        assert store.history_before(session_id, 'next') == contexts[0]
        store.clear_history(session_id)
        assert store.get(session_id)['project_id'] == project['id']
        assert not store.get(session_id)['runs']
        assert list(store.events_after('first')) == []
        store.start(session_id, 'after-clear', 'Fresh', None, str(tmp_path))
        assert store.history_before(session_id, 'after-clear') == []
    finally:
        store.close()


def test_large_compaction_fits_serialized_input_and_carries_summary():
    earlier = [{'role': 'user', 'content': ('中文 "引号" \\路径\n' * 2800)},
               {'role': 'assistant', 'content': 'Use staging.'}]
    latest = [{'role': 'user', 'content': 'Next question'},
              {'role': 'assistant', 'content': 'Next answer'}]
    batches = []

    class Model:
        async def complete(self, messages, tools):
            assert estimate_tokens(messages) <= 8192 - 2048 - 512
            assert tools == []
            payload = json.loads(messages[-1]['content'])
            assert payload['previous_handoff'] == (f'Staging {len(batches)}' if batches else '')
            batches.append(payload['history_fragment'])
            return {'content': f'Staging {len(batches)}'}

    def model_factory(max_tokens):
        assert max_tokens == 2048
        return Model()

    result = asyncio.run(summarize_earlier(earlier + latest, model_factory,
                                          window=8192, max_output=2048))
    assert len(batches) > 1
    assert json.loads(''.join(batches)) == earlier
    assert result[0]['content'].endswith(f'Staging {len(batches)}')
    assert result[-2:] == latest
