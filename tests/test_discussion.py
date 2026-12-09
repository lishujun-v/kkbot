import asyncio
import json
from types import SimpleNamespace

import pytest

from kkbot.plugins.discussion.service import Discussions
from kkbot.plugins.settings.paths import AppPaths


PARTICIPANTS = [
    {'name': '维护者', 'description': '关注维护成本'},
    {'name': '设计师', 'description': '关注用户上手'},
    {'name': '使用者', 'description': '关注现有工作流'},
]


def configuration(**options):
    return {
        'topic': '如何部署', 'goal': '选一个可维护的首发方案', 'roles': PARTICIPANTS,
        'count': 3, 'max_rounds': 3, 'concurrency': 2, **options,
    }


class Model:
    def __init__(self, *, consensus_round=2, fail=False):
        self.calls = []
        self.active = self.parallelism = 0
        self.consensus_round = consensus_round
        self.fail = fail

    async def stream(self, messages, tools, emit):
        assert not tools
        self.active += 1
        self.parallelism = max(self.parallelism, self.active)
        try:
            data = json.loads(messages[-1]['content'])
            self.calls.append(data)
            await asyncio.sleep(0)
            emit('thinking', 'not persisted')
            if 'speaker' in data:
                name = data['speaker']['name']
                if self.fail and name == PARTICIPANTS[-1]['name']:
                    raise RuntimeError('test failure')
                answer = {
                    'conclusion': f"{name}的第{data['round']}轮结论",
                    'peer_views': [
                        {'name': peer['name'], 'stance': 'qualify', 'comment': '同意方向，保留迁移方案。'}
                        for peer in data['peers']
                    ] + [{'name': '陌生人', 'stance': 'agree', 'comment': '应忽略'}],
                }
            elif 'count' in data:
                answer = {'roles': PARTICIPANTS}
            else:
                consensus = data['round'] >= self.consensus_round
                answer = {'consensus': consensus, 'summary': '优先单机部署',
                          'differences': [] if consensus else ['保留容器部署吗？'],
                          'divergence': 0 if consensus else 3}
            return {'content': json.dumps(answer), 'reasoning_content': 'not persisted'}
        finally:
            self.active -= 1


def service_for(tmp_path, model):
    paths = AppPaths(tmp_path)
    paths.workspace.mkdir(exist_ok=True)
    settings = SimpleNamespace(load=lambda: {'id': 'test', 'model': 'mock', 'api_key': 'fake'},
                               select=lambda _: {'id': 'test', 'model': 'mock', 'api_key': 'fake'})
    service = Discussions(paths, settings, lambda _: model)
    service.open()
    return service


def test_discussion_uses_only_current_conclusions_and_stops_on_consensus(tmp_path):
    asyncio.run(check_consensus(tmp_path))


async def check_consensus(tmp_path):
    model = Model()
    service = service_for(tmp_path, model)
    project = service.paths.workspace / 'demo'
    project.mkdir()
    (project / 'README.md').write_text('部署资料', encoding='utf-8')
    try:
        draft = configuration(materials=['demo'])
        assert await service.generate(draft) == PARTICIPANTS
        state = await service.create(draft)
        await service.tasks[state['id']]
        state = service.store.get(state['id'])
        assert state['status'] == 'completed'
        assert state['stop_reason'] == 'consensus'
        assert state['round'] == 2
        assert model.parallelism == 2
        calls = [call for call in model.calls if 'speaker' in call]
        assert all(item['conclusion'] is None for call in calls[:2] for item in call['peers'])
        assert all(item['conclusion'] for item in calls[2]['peers'])
        assert calls[3]['focus_questions'] == ['保留容器部署吗？']
        assert '第1轮' in calls[3]['previous_conclusion']
        assert '部署资料' in calls[0]['materials'][0]['content']
        assert len(state['conclusions']) == 3
        assert all('第2轮' in item['text'] for item in state['conclusions'].values())
        assert state['divergence_history'] == [{'round': 1, 'level': 3}, {'round': 2, 'level': 0}]
        assert state['conclusions']['维护者']['peer_views'] == [
            {'name': '设计师', 'stance': 'qualify', 'comment': '同意方向，保留迁移方案。'},
            {'name': '使用者', 'stance': 'qualify', 'comment': '同意方向，保留迁移方案。'},
        ]
        assert 'peer_views' not in json.dumps(model.calls)
        assert 'not persisted' not in json.dumps(state)
    finally:
        await service.close()


def test_failed_batch_resumes_after_restart_and_round_limit_keeps_disagreement(tmp_path):
    asyncio.run(check_resume(tmp_path))


async def check_resume(tmp_path):
    model = Model(fail=True, consensus_round=2)
    service = service_for(tmp_path, model)
    try:
        state = await service.create(configuration(max_rounds=1))
        discussion_id = state['id']
        await service.tasks[discussion_id]
        failed = service.store.get(discussion_id)
        assert failed['status'] == 'failed'
        assert len(failed['conclusions']) == 2
        assert all(not conclusion['peer_views'] for conclusion in failed['conclusions'].values())
        # A persisted snapshot from before divergence tracking remains resumable.
        del failed['divergence_history']
        service.store.save(failed)
    finally:
        await service.close()
    model = Model(consensus_round=2)
    service = service_for(tmp_path, model)
    try:
        service.resume(discussion_id)
        await service.tasks[discussion_id]
        completed = service.store.get(discussion_id)
        assert completed['stop_reason'] == 'round_limit'
        assert completed['verdict']['differences'] == ['保留容器部署吗？']
        assert completed['divergence_history'] == [{'round': 1, 'level': 3}]
        assert len(model.calls) == 2  # Only the pending participant and the judge.
        with pytest.raises(ValueError, match='同时发言'):
            await service.create(configuration(concurrency=4))
    finally:
        await service.close()


def test_discussion_speaking_status_updates_before_atomic_batch_commit(tmp_path):
    async def check_status():
        release = asyncio.Event()

        class StaggeredModel(Model):
            async def stream(self, messages, tools, emit):
                data = json.loads(messages[-1]['content'])
                if data.get('speaker', {}).get('name') == '设计师':
                    await release.wait()
                return await super().stream(messages, tools, emit)

        service = service_for(tmp_path, StaggeredModel())
        try:
            state = await service.create(configuration(max_rounds=1))
            async with asyncio.timeout(2):
                while service.store.get(state['id'])['speaking'] != ['设计师']:
                    await asyncio.sleep(0)
            pending = service.store.get(state['id'])
            assert pending['stage'] == 'speaking'
            assert pending['conclusions'] == {}
            release.set()
            await service.tasks[state['id']]
            assert service.store.get(state['id'])['speaking'] == []
        finally:
            await service.close()

    asyncio.run(check_status())
