"""Run and resume a discussion using only each participant's latest conclusion."""
import asyncio
from datetime import datetime, timezone
from importlib.resources import files
from uuid import uuid4

from ..observability.logging import get_logger
from .agents import CONCLUSION_LIMIT, complete_json, field, peer_views, roles
from .materials import snapshot_materials
from .store import DiscussionStore

log = get_logger(__name__)
MAX_PARTICIPANTS = 8
MAX_ROUNDS = 12


def prompt(name):
    return files(__package__).joinpath(f'{name}.md').read_text(encoding='utf-8').strip()


def integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label}必须为 {minimum}–{maximum} 的整数')
    return value


def subject(payload):
    return {'topic': field(payload, 'topic', 240), 'goal': field(payload, 'goal', 1000)}


class Discussions:
    def __init__(self, paths, settings, model_factory):
        self.paths = paths
        self.settings = settings
        self.model_factory = model_factory
        self.tasks = {}
        self.store = None
        self.listeners = set()

    def on_result(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def open(self):
        self.store = DiscussionStore(self.paths.data / 'discussions.sqlite3')
        for state in self.store.active():
            self.save(state, status='interrupted', stage='idle', speaking=[], error='服务已重启，可以从已保存的进度继续')

    async def close(self):
        tasks = tuple(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.store.close()

    def save(self, state, **changes):
        state.update(changes, updated_at=datetime.now(timezone.utc).isoformat(), revision=state.get('revision', 0) + 1)
        self.store.save(state)
        if changes.get('status') in ('completed', 'failed', 'interrupted'):
            for listener in tuple(self.listeners):
                listener(state['status'])

    def model(self, model_id):
        if model_id is not None and (not isinstance(model_id, str) or not model_id):
            raise ValueError('模型标识无效')
        settings = self.settings.select(model_id) if model_id is not None else self.settings.load()
        if not settings.get('api_key') or not settings.get('model'):
            raise ValueError('请先在设置中配置模型和 API Key')
        settings = dict(settings)
        context = settings.get('context_window') or 32768
        settings['max_tokens'] = min(settings.get('max_tokens') or 4096, 8192, max(256, context // 3))
        if settings.get('thinking_token_budget') is not None:
            settings['thinking_token_budget'] = min(settings['thinking_token_budget'], max(1, settings['max_tokens'] // 2))
        return self.model_factory(settings), settings.get('id') or model_id, settings['model']

    async def generate(self, payload):
        premise = subject(payload)
        count = integer(payload.get('count'), 2, MAX_PARTICIPANTS, '参与人数')
        model, _, _ = self.model(payload.get('model_id'))
        materials = await asyncio.to_thread(snapshot_materials, payload.get('materials', []), self.paths.workspace)
        result = await complete_json(model, prompt('roles'), {**premise, 'count': count}, materials)
        return roles(result.get('roles'), count)

    async def create(self, payload):
        premise = subject(payload)
        count = integer(payload.get('count'), 2, MAX_PARTICIPANTS, '参与人数')
        participants = roles(payload.get('roles'), count)
        rounds = integer(payload.get('max_rounds'), 1, MAX_ROUNDS, '最大讨论轮次')
        concurrency = integer(payload.get('concurrency'), 1, count, '同时发言人数')
        model, model_id, model_name = self.model(payload.get('model_id'))
        materials = await asyncio.to_thread(snapshot_materials, payload.get('materials', []), self.paths.workspace)
        state = {
            'id': uuid4().hex, **premise, 'participants': participants, 'materials': materials,
            'max_rounds': rounds, 'concurrency': concurrency, 'model_id': model_id, 'model_name': model_name,
            'round': 1, 'conclusions': {}, 'verdict': None, 'divergence_history': [], 'stop_reason': None,
        }
        self.start(state, model)
        return state

    def start(self, state, model):
        self.save(state, status='running', stage='queued', speaking=[], error=None)
        task = asyncio.create_task(self.run(state, model))
        discussion_id = state['id']
        self.tasks[discussion_id] = task

        def discard(finished):
            if self.tasks.get(discussion_id) is finished:
                self.tasks.pop(discussion_id)

        task.add_done_callback(discard)

    def resume(self, discussion_id):
        state = self.store.get(discussion_id)
        if state['status'] not in ('failed', 'interrupted'):
            raise ValueError('只有失败或中断的讨论可以继续')
        model, _, _ = self.model(state['model_id'])
        self.start(state, model)
        return state

    async def run(self, state, model):
        try:
            await self.discuss(state, model)
        except asyncio.CancelledError:
            self.save(state, status='interrupted', stage='idle', speaking=[], error='讨论已中断，可以从已保存的进度继续')
            raise
        except Exception as exc:
            log.warning('Discussion {} failed in round {} ({})', state['id'], state['round'], type(exc).__name__)
            error = str(exc) if type(exc) in (ValueError, TimeoutError) else '模型请求失败，请检查模型配置后继续'
            self.save(state, status='failed', stage='idle', speaking=[], error=error)

    async def discuss(self, state, model):
        participants = state['participants']
        materials = state['materials']
        conclusions = state['conclusions']
        premise = {key: state[key] for key in ('topic', 'goal', 'max_rounds')}
        participant_prompt, judge_prompt = prompt('participant'), prompt('judge')
        concurrency = state['concurrency']

        def latest(exclude=None):
            return [
                {'name': person['name'], 'conclusion': conclusions.get(person['name'], {}).get('text')}
                for person in participants if person['name'] != exclude
            ]

        async def speak(person, payload):
            name = person['name']
            peers = latest(exclude=name)
            try:
                result = await complete_json(model, participant_prompt, {
                    **payload, 'speaker': person, 'peers': peers,
                    'previous_conclusion': conclusions.get(name, {}).get('text'),
                    'focus_questions': state['verdict']['differences'] if state['verdict'] else [],
                }, materials)
                return {
                    'text': field(result, 'conclusion', CONCLUSION_LIMIT),
                    'round': payload['round'],
                    'peer_views': peer_views(result.get('peer_views'), peers),
                }
            finally:
                self.save(state, speaking=[speaker for speaker in state['speaking'] if speaker != name])

        for number in range(state['round'], state['max_rounds'] + 1):
            payload = {**premise, 'round': number}
            remaining = [
                person for person in participants
                if conclusions.get(person['name'], {}).get('round') != number
            ]
            for offset in range(0, len(remaining), concurrency):
                batch = remaining[offset:offset + concurrency]
                names = [person['name'] for person in batch]
                self.save(state, round=number, stage='speaking', speaking=names)
                # Commit together so all participants in a parallel batch see the same snapshot.
                results = await asyncio.gather(*(speak(person, payload) for person in batch), return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException):
                        raise result
                conclusions.update(zip(names, results))
                self.save(state)
            self.save(state, round=number, stage='judging', speaking=[])
            result = await complete_json(model, judge_prompt, {**payload, 'conclusions': latest()}, materials)
            consensus, differences = result.get('consensus'), result.get('differences')
            if (type(consensus) is not bool or not isinstance(differences, list) or len(differences) > 5
                    or consensus == bool(differences)
                    or any(not isinstance(item, str) or not 1 <= len(item.strip()) <= 240 for item in differences)):
                raise ValueError('法官返回的共识或分歧格式无效，可以继续重试裁决')
            verdict = {'round': number, 'consensus': consensus, 'summary': field(result, 'summary', 2400),
                       'differences': [item.strip() for item in differences]}
            level = result.get('divergence')
            if consensus:
                level = 0
            elif type(level) is not int or not 1 <= level <= 3:
                level = None
            state.setdefault('divergence_history', []).append({'round': number, 'level': level})
            if consensus or number == state['max_rounds']:
                self.save(state, verdict=verdict, status='completed', stage='idle',
                          stop_reason='consensus' if consensus else 'round_limit')
                return
            self.save(state, verdict=verdict, round=number + 1, stage='queued')
