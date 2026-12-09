"""Generate and validate a bounded task dependency graph."""
import json
import re

from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT, selected_model
from ...model.nodes import usage_event
from ...model.retry import request_with_retry


def validate_plan(value):
    if not isinstance(value, dict) or not isinstance(value.get('steps'), list) or not 1 <= len(value['steps']) <= 12:
        raise ValueError('计划须包含 1 到 12 个步骤')
    steps, ids = [], set()
    for item in value['steps']:
        if not isinstance(item, dict):
            raise ValueError('计划步骤格式无效')
        ident, title, goal, deps = (item.get(k) for k in ('id', 'title', 'goal', 'depends_on'))
        if not isinstance(ident, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,40}', ident) or ident in ids:
            raise ValueError('计划步骤 ID 无效或重复')
        if not all(isinstance(x, str) and x.strip() and len(x) <= 2000 for x in (title, goal)):
            raise ValueError('计划步骤标题或目标无效')
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps) or len(set(deps)) != len(deps):
            raise ValueError('计划步骤依赖无效')
        ids.add(ident)
        steps.append({'id': ident, 'title': title.strip(), 'goal': goal.strip(), 'depends_on': deps})
    if any(d not in ids for step in steps for d in step['depends_on']):
        raise ValueError('计划包含不存在的依赖')
    done, ordered = set(), []
    while len(ordered) < len(steps):
        ready = next((s for s in steps if s['id'] not in done and set(s['depends_on']) <= done), None)
        if ready is None:
            raise ValueError('计划依赖存在循环')
        done.add(ready['id'])
        ordered.append(ready)
    return ordered


def parse_json(text):
    if not isinstance(text, str):
        raise ValueError('模型没有返回计划')
    text = text.strip()
    if text.startswith('```') and text.endswith('```'):
        text = '\n'.join(text.splitlines()[1:-1])
    return json.loads(text)


class PlannerPlugin(BuiltinPlugin):
    name = 'planner'
    inject = (ENVIRONMENT, 'context.prepare')
    provides = ('agent.planner',)

    def setup(self, ctx):
        config, initial_model = ctx.get(ENVIRONMENT)
        prepare = ctx.get('context.prepare')

        async def plan(state, recovery=None):
            await ctx.serial('agent.before_plan', state)
            instruction = ('Create a concise executable plan for the user request. Return only JSON: '
                '{"steps":[{"id":"step1","title":"short title","goal":"specific outcome",'
                '"depends_on":[]}]}. Use 1-12 steps, IDs ASCII, dependencies form a DAG. '
                'Do not execute tools. Do not include a final response step. '
                'Use the user language for titles and goals.')
            if recovery:
                instruction += (' This is a recovery plan. Preserve and reuse all completed or partially completed work, '
                    'existing files and tool results in the conversation. Do not repeat completed work unless necessary. '
                    'Plan only the remaining work and address the failure. Recovery details: ' + recovery)
            task = state['messages'][-1]['content']
            messages = [*state['messages'][:-1], {'role': 'user', 'content': task + '\n\n' + instruction}]
            error = None
            for _ in range(2):
                model = selected_model(config, initial_model)
                prepared = await prepare(messages, [], persist=False)
                response = await request_with_retry(lambda: model.complete(prepared, []), config.emit)
                if config.emit and isinstance(response, dict):
                    config.emit(usage_event(response.get('_usage'), model, state['iteration']))
                try:
                    if not isinstance(response, dict) or response.get('tool_calls'):
                        raise ValueError('规划返回格式无效')
                    return validate_plan(parse_json(response.get('content')))
                except (ValueError, TypeError) as exc:
                    error = exc
                    messages[-1] = {'role': 'user', 'content': task + '\n\n' + instruction +
                                    f'\nPrevious plan was invalid: {exc}. Return corrected JSON only.'}
            raise ValueError(f'无法生成有效计划：{error}')
        ctx.provide('agent.planner', plan)


Plugin = PlannerPlugin
