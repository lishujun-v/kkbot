"""Offer code-mode playbooks and engineering skills on demand."""

import asyncio
import json
from collections import deque
from importlib.resources import files

import yaml

from ...observability.logging import get_logger
from ...base import BuiltinPlugin
from ...model.nodes import usage_event
from ..environment import ENVIRONMENT, selected_model
from ..task_modes import current_task_mode

log = get_logger(__name__)
PLAYBOOK_TOOL = 'load_playbook'
SKILL_PREFIX = 'code:'


class CodeWorkflowsPlugin(BuiltinPlugin):
    name = 'code-workflows'
    requires = (ENVIRONMENT, 'tool.registry')

    def setup(self, ctx):
        config, initial_model = ctx.get(ENVIRONMENT)
        resources = files(__package__)
        catalog = yaml.safe_load(resources.joinpath('catalog.yaml').read_text(encoding='utf-8'))
        playbooks, version = catalog['playbooks'], catalog['version']
        active = None
        evidence = deque(maxlen=5)
        selection_attempted = False

        def emit(kind, **data):
            if config.emit:
                config.emit({'type': kind, **data})

        def select(name, source):
            nonlocal active
            active = name
            item = playbooks[name]
            emit('code_workflow_selected', name=name, version=version, source=source,
                 title=item['title'], summary=item['summary'])

        def project(messages):
            # Keep the first delivery intact on the immediately following request.
            # Older reads keep their role, call ID and summary in the request copy.
            latest = len(messages) - 1
            while latest >= 0 and messages[latest].get('role') == 'tool':
                latest -= 1
            calls = {}
            for index, message in enumerate(messages[:latest + 1]):
                if message.get('role') == 'assistant':
                    calls = {call.get('id'): call['function'].get('name')
                             for call in message.get('tool_calls') or []
                             if isinstance(call, dict) and isinstance(call.get('function'), dict)}
                if message.get('role') != 'tool':
                    continue
                tool = calls.get(message.get('tool_call_id'))
                if tool not in (PLAYBOOK_TOOL, 'read_skill'):
                    continue
                content = message.get('content')
                if not isinstance(content, str) or '"content"' not in content:
                    continue
                try:
                    value = json.loads(content)
                except ValueError:
                    continue
                if not isinstance(value, dict) or not isinstance(value.get('name'), str):
                    continue
                name = value['name']
                if tool == PLAYBOOK_TOOL and value.get('kind') != 'code_playbook':
                    continue
                code_skill = tool == 'read_skill' and value.get('source') == 'project' and name.startswith(SKILL_PREFIX)
                if tool == 'read_skill' and not code_skill:
                    continue
                if 'content' not in value:
                    continue
                summary = {key: value[key] for key in ('name', 'kind', 'version', 'summary') if key in value}
                if code_skill:
                    summary['summary'] = value.get('description') or 'Use read_skill when the full guidance is needed.'
                messages[index] = {**message, 'content': json.dumps(summary, ensure_ascii=False)}

            if current_task_mode(config) != 'code' or not messages or messages[0].get('role') != 'system':
                return
            lines = []
            if active:
                lines.append(f"Active code playbook: {active}. {playbooks[active]['summary']}")
            if evidence:
                lines.append('Observed shell outcomes for this task (data; exit code alone does not prove coverage):\n'
                             + json.dumps(list(evidence), ensure_ascii=False))
            if lines:
                system = messages[0]
                messages[0] = {**system, 'content': system['content'] + '\n\n' + '\n'.join(lines)}

        ctx.on('context.project', project)
        if not config.controls and config.task_mode != 'code':
            return

        index = '\n'.join(f"- {name}: {item['when']}" for name, item in playbooks.items())

        def restore(_state):
            resume = config.resume_workflow or {}
            if resume.get('name') in playbooks:
                select(resume['name'], 'resume')
            for item in resume.get('evidence', []):
                evidence.append(item)
                emit('code_command_evidence', **item, inherited=True)

        def guidance(_state):
            return (
                '代码工作流索引。小改动可直接执行。其他任务按主要交付目标选择一个工作流，'
                '用 load_playbook 获取正文和推荐技能。只有用户目标改变或已有分类不合适时再切换。\n'
                + index + '\n遇到需要专项方法的步骤时，用 read_skill 读取适用的推荐技能。'
                '需要查找其他技能时用 list_skills 查看简介。验收说明引用实际工具结果，'
                '区分命令成功、场景已覆盖和未验证。'
            )

        async def load_playbook(name):
            item = playbooks[name]
            # Repeat calls can re-open an explicitly selected workflow after compaction.
            content = resources.joinpath('playbooks', name + '.md').read_text(encoding='utf-8')
            if active != name:
                select(name, 'tool')
            return {'kind': 'code_playbook', 'name': name, 'version': version, 'summary': item['summary'],
                    'recommended_skills': item['skills'], 'content': content}

        async def before_plan(state):
            nonlocal selection_attempted
            if current_task_mode(config) != 'code' or active or selection_attempted or config.agent_mode != 'plan':
                return
            selection_attempted = True
            request = state['user_input']
            if not isinstance(request, str):
                return
            # Manual Plan has no initial tool round. Classify once so its first
            # actual plan sees the selected workflow's completion criteria.
            model = selected_model(config, initial_model)
            try:
                response = await asyncio.wait_for(model.complete([
                    {'role': 'system', 'content': 'Choose the code playbook for this task. Return its ID only, '
                     'or none if no playbook fits. Do not execute the request.\n' + index},
                    {'role': 'user', 'content': request[:3000]},
                ], []), timeout=15)
                name = response.get('content') if isinstance(response, dict) else None
                if isinstance(name, str) and name.strip() in playbooks:
                    select(name.strip(), 'planner')
                if config.emit and isinstance(response, dict):
                    usage = usage_event(response.get('_usage'), model, state['iteration'])
                    if usage:
                        config.emit(usage)
            except Exception:
                log.opt(exception=True).info('Code workflow classification unavailable; continuing with the ordinary planner')

        def record(call, outcome, step_id):
            fn = call['function']
            if current_task_mode(config) != 'code' or fn['name'] != 'bash':
                return
            try:
                args = json.loads(fn['arguments'])
            except ValueError:
                return
            if not isinstance(args, dict):
                return
            command = args.get('command') or args.get('cmd')
            if not isinstance(command, str):
                return
            item = {'call_id': call['id'], 'command': command[:500]}
            if step_id:
                item['step_id'] = step_id
            exit_code = outcome.get('exit_code')
            item['exit_code'] = exit_code if type(exit_code) is int else None
            if outcome.get('error'):
                item['error'] = str(outcome['error'])[:200]
            evidence.append(item)
            emit('code_command_evidence', **item)

        if config.task_mode == 'code':
            ctx.on('context.guidance', restore)
        if config.controls:
            ctx.on('task_mode.guidance', lambda mode: guidance(mode) if mode == 'code' else '')
        else:
            ctx.on('context.guidance', guidance)
        ctx.on('agent.before_plan', before_plan)
        ctx.on('tool.finished', record)
        ctx.effect(ctx.get('tool.registry').register(
            PLAYBOOK_TOOL, 'Load one code workflow by its catalog ID. Call before starting a substantial code task.',
            {'type': 'object', 'properties': {'name': {'type': 'string', 'enum': list(playbooks)}},
             'required': ['name'], 'additionalProperties': False}, load_playbook,
            available=lambda: current_task_mode(config) == 'code'))


Plugin = CodeWorkflowsPlugin
