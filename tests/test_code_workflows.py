import json
from copy import deepcopy

import tempfile
import unittest
from importlib.resources import files
from pathlib import Path

import yaml

from kkbot.plugins.agent.composition import DEFAULT_PLUGINS
from kkbot.plugins.agent.code_workflows import CodeWorkflowsPlugin
from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.sessions.session.main import SessionStore


def call(call_id, tool_name, **args):
    return {'role': 'assistant', 'content': None, 'tool_calls': [{
        'id': call_id, 'type': 'function',
        'function': {'name': tool_name, 'arguments': json.dumps(args)},
    }]}


def answer(content):
    return {'role': 'assistant', 'content': content}


class ScriptedModel:
    def __init__(self, *answers):
        self.responses = iter(answers)
        self.requests = []

    async def complete(self, messages, tools):
        self.requests.append((deepcopy(messages), [item['function']['name'] for item in tools]))
        return next(self.responses)


def tool_payload(messages, call_id):
    return json.loads(next(m['content'] for m in messages if m.get('tool_call_id') == call_id))


class CodeWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp_path = Path(directory.name)

    async def test_code_workflow_progressive_reads_and_shell_evidence(self):
        tmp_path = self.tmp_path
        model = ScriptedModel(
            call('p', 'load_playbook', name='bug-fix'),
            call('s', 'read_skill', name='code:same-surface-verification'),
            call('b', 'bash', command='printf "checked"; exit 7'),
            answer('done'),
        )
        events = []
        state = await run_agent('修复回归', model, Config(data_dir=tmp_path, workdir=tmp_path, task_mode='code'),
                                observe=events.append)
        assert state['status'] == 'completed'
        first, tools = model.requests[0]
        assert {'load_playbook', 'read_skill'} <= set(tools)
        assert 'bug-fix' in first[0]['content']
        assert '记录触发条件' not in first[0]['content']
        assert '复用报告中的入口' not in first[0]['content']
        playbook = tool_payload(model.requests[1][0], 'p')
        assert '记录触发条件' in playbook['content']
        assert 'code:same-surface-verification' in playbook['recommended_skills']
        assert 'content' not in tool_payload(model.requests[2][0], 'p')
        assert '复用报告中的入口' in tool_payload(model.requests[2][0], 's')['content']
        assert 'content' not in tool_payload(model.requests[3][0], 's')
        assert '记录触发条件' in tool_payload(state['messages'], 'p')['content']
        assert '复用报告中的入口' in tool_payload(state['messages'], 's')['content']
        evidence = next(e for e in events if e.get('type') == 'code_command_evidence')
        assert evidence['call_id'] == 'b'
        assert evidence['exit_code'] == 7
        assert evidence['command'] == 'printf "checked"; exit 7'
        assert 'Observed shell outcomes' in model.requests[3][0][0]['content']


    async def test_code_skills_follow_mode_independently_of_playbook_plugin(self):
        tmp_path = self.tmp_path
        for mode, installed in [('general', True), ('research', True), ('code', False)]:
            with self.subTest(mode=mode, installed=installed):
                model = ScriptedModel(call('catalog', 'list_skills'), answer('done'))
                plugins = [plugin for plugin in DEFAULT_PLUGINS if installed or plugin != CodeWorkflowsPlugin]
                state = await run_agent('test', model, Config(data_dir=tmp_path, workdir=tmp_path, task_mode=mode), plugins=plugins)
                assert state['status'] == 'completed'
                messages, tools = model.requests[0]
                assert 'load_playbook' not in tools
                assert 'code:same-surface-verification' not in messages[0]['content']
                skills = tool_payload(model.requests[1][0], 'catalog')['skills']
                assert any(skill['name'] == 'code:same-surface-verification' for skill in skills) == (mode == 'code')

    async def test_performance_playbook_and_recommended_skill_load_on_demand(self):
        model = ScriptedModel(
            call('list', 'list_skills'),
            call('workflow', 'load_playbook', name='performance'),
            call('method', 'read_skill', name='code:benchmark-discipline'),
            answer('完成'),
        )
        state = await run_agent('首帧太慢，帮我优化', model, Config(
            data_dir=self.tmp_path, workdir=self.tmp_path, task_mode='code'))
        assert state['status'] == 'completed'
        listed = tool_payload(model.requests[1][0], 'list')['skills']
        benchmark = next(skill for skill in listed if skill['name'] == 'code:benchmark-discipline')
        assert benchmark['label'] == ['代码']
        assert 'content' not in benchmark
        assert '交替跑前后版本' not in model.requests[0][0][0]['content']
        playbook = tool_payload(model.requests[2][0], 'workflow')
        assert '交替跑前后版本' in playbook['content']
        assert 'code:benchmark-discipline' in playbook['recommended_skills']
        assert '两侧用相同设置' in tool_payload(model.requests[3][0], 'method')['content']
        assert 'content' not in tool_payload(model.requests[3][0], 'workflow')

    async def test_catalog_references_visible_skills_and_packaged_playbooks(self):
        resources = files('kkbot.plugins.agent.code_workflows')
        catalog = yaml.safe_load(resources.joinpath('catalog.yaml').read_text(encoding='utf-8'))
        model = ScriptedModel(call('list', 'list_skills'), answer('完成'))
        await run_agent('列出技能', model, Config(
            data_dir=self.tmp_path, workdir=self.tmp_path, task_mode='code'))
        skills = {skill['name'] for skill in tool_payload(model.requests[1][0], 'list')['skills']
                  if skill['source'] == 'project' and skill['label'] == ['代码']}
        for name, entry in catalog['playbooks'].items():
            with self.subTest(playbook=name):
                assert resources.joinpath('playbooks', name + '.md').is_file()
                assert set(entry['skills']) <= skills

    async def test_manual_plan_uses_selected_workflow_and_keeps_step_evidence(self):
        tmp_path = self.tmp_path
        model = ScriptedModel(
            answer('feature'),
            answer(json.dumps({'steps': [{'id': 'implementation', 'title': '实现', 'goal': '检查', 'depends_on': []}]})),
            call('b', 'bash', cmd='printf checked'),
            answer(json.dumps({'status': 'completed', 'summary': '检查完成'})),
            answer('完成'),
        )
        events = []
        state = await run_agent('新增功能', model, Config(data_dir=tmp_path, workdir=tmp_path,
                                                          task_mode='code', agent_mode='plan'), observe=events.append)
        assert state['status'] == 'completed'
        assert 'Active code playbook: feature' in model.requests[1][0][0]['content']
        assert 'Observed shell outcomes' in model.requests[-1][0][0]['content']
        record = next(event for event in events if event.get('type') == 'code_command_evidence')
        assert (record['step_id'], record['exit_code']) == ('implementation', 0)


    async def test_interrupted_code_session_restores_workflow_and_evidence(self):
        tmp_path = self.tmp_path
        store = SessionStore(tmp_path)
        store.start('s', 'old', '修复回归', None, str(tmp_path), 'react', task_mode='code')
        store.event('old', {'type': 'code_workflow_selected', 'name': 'bug-fix', 'version': 1})
        store.event('old', {'type': 'code_command_evidence', 'call_id': 'old-check',
                            'command': 'pytest example.py', 'exit_code': 0})
        store.event('old', {'type': 'cancelled'})
        store.start('s', 'new', '继续', None, str(tmp_path), 'react', task_mode='code')
        assert store.resumable_code_workflow('s', 'new', '/other-workspace') is None
        resume = store.resumable_code_workflow('s', 'new', str(tmp_path))
        model = ScriptedModel(answer('继续完成'))
        events = []
        await run_agent('继续', model, Config(data_dir=tmp_path, workdir=tmp_path, task_mode='code',
                                            resume_workflow=resume), observe=events.append,
                        history=store.history_before('s', 'new'))
        system = model.requests[0][0][0]['content']
        assert 'Active code playbook: bug-fix' in system
        assert 'pytest example.py' in system
        assert next(e for e in events if e.get('type') == 'code_workflow_selected')['source'] == 'resume'
        assert next(e for e in events if e.get('type') == 'code_command_evidence')['inherited']
        store.db.close()
