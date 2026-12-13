import asyncio
import json
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path
from kkbot.plugins.agent.service import Config, run_agent

# 模型空回复时，重试请求临时追加的提示语；措辞改动时测试随之更新。
EMPTY_REPLY_INSTRUCTION = files('kkbot.plugins.model').joinpath('empty_reply.md').read_text(encoding='utf-8').strip()


class FakeModel:
    def __init__(self, messages): self.messages = iter(messages)
    async def complete(self, messages, tools): return next(self.messages)


def mentions_instruction(messages):
    """提示语是否出现在这批消息里；用于区分临时重试请求与会话历史。"""
    return any(EMPTY_REPLY_INSTRUCTION in str(message.get('content') or '') for message in messages)


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_model_response_retried_without_polluting_history(self):
        """模型空回复时带提示语重试一次，且提示语不留在会话历史里。"""
        class EmptyThenAnswer:
            def __init__(self): self.requests = []
            async def complete(self, messages, tools):
                self.requests.append([{key: value for key, value in message.items()} for message in messages])
                return {'role': 'assistant', 'content': None} if len(self.requests) == 1 else {'role': 'assistant', 'content': 'done'}
        model = EmptyThenAnswer()
        events = []
        with tempfile.TemporaryDirectory() as directory:
            state = await run_agent('test', model,
                                    Config(data_dir=Path(directory), workdir=Path(directory)),
                                    observe=events.append)
        # 空回复被重试救回，用户拿到有效答案。
        self.assertEqual(state['final_answer'], 'done')
        self.assertEqual(len(model.requests), 2)
        self.assertIn('model_retry', [event.get('type') for event in events])
        # 第一次是原始请求，第二次才带上要求重新作答的提示语。
        self.assertFalse(mentions_instruction(model.requests[0]))
        self.assertTrue(mentions_instruction(model.requests[1]))
        # 重试只追加提示语，其余消息原样保留。
        self.assertEqual(model.requests[1][1:], model.requests[0][1:])
        # 提示语只作用于重试那一次请求，不写回会话历史。
        self.assertFalse(mentions_instruction(state['messages']))
        self.assertEqual([message['role'] for message in state['messages']], ['system', 'user', 'assistant'])

    async def test_repeated_empty_model_response_is_explained(self):
        model = FakeModel([{'role': 'assistant', 'content': None}] * 2)
        with tempfile.TemporaryDirectory() as directory:
            state = await run_agent('test', model, Config(data_dir=Path(directory), workdir=Path(directory)))
        self.assertEqual(state['status'], 'failed')
        self.assertIn('重试后', state['stop_reason'])

    async def test_loads_system_prompt_from_markdown(self):
        class CapturingModel:
            async def complete(self, messages, tools):
                self.messages = messages
                return {'role': 'assistant', 'content': 'done'}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data, project, workspace = (root / name for name in ('data', 'project', 'workspace'))
            for folder in (data, project, workspace):
                folder.mkdir()
            prompt = '# Custom instructions\nAlways respond concisely.'
            (data / 'system_prompt.md').write_text(prompt, encoding='utf-8')
            model = CapturingModel()
            events = []
            await run_agent('清理一下你的会话信息', model,
                            Config(data_dir=data, workdir=project, trace_dir=workspace,
                                   web_shell=True, execution_mode='ask'), observe=events.append)
            self.assertEqual((data / 'system_prompt.md').read_text(encoding='utf-8'), prompt)
        system = model.messages[0]['content']
        self.assertIn(prompt, system)
        self.assertIn('工作区相对路径', system)
        self.assertIn('同一条助手消息中发出多个独立工具调用', system)
        trace = next(event for event in events if event.get('type') == 'trace_context')
        for knowledge in ('普通会话和项目会话', 'conversations.sqlite3', '独立 JSONL 轨迹',
                          str(project), str(workspace / 'sessions'), '"当前 工具执行模式": "授权"'):
            self.assertIn(knowledge, trace['context'])
        self.assertEqual(system, '\n\n'.join([trace['system'], trace['context']]))

    async def test_one_model_round_can_read_two_files(self):
        class Model:
            async def complete(self, messages, tools):
                if messages[-1]['role'] == 'user':
                    return {'role': 'assistant', 'tool_calls': [
                        {'id': name, 'type': 'function', 'function': {
                            'name': 'read_file', 'arguments': json.dumps({'path': name+'.md'})
                        }} for name in ('first', 'second')
                    ]}
                self.results = [(message['tool_call_id'], json.loads(message['content'])['text'])
                                for message in messages if message['role'] == 'tool']
                return {'role': 'assistant', 'content': 'done'}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'first.md').write_text('one')
            (root / 'second.md').write_text('two')
            model = Model()
            config = Config(data_dir=root, workdir=root)
            result = await run_agent('read both files', model, config)
        self.assertEqual(config.max_iterations, 1000)
        self.assertEqual(result['iteration'], 2)
        self.assertEqual(model.results, [('first', 'one'), ('second', 'two')])

    async def test_bash_loop(self):
        call = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call_1', 'type': 'function', 'function': {'name': 'bash', 'arguments': json.dumps({'command': 'printf hello'})}}]}
        model = FakeModel([call, {'role': 'assistant', 'content': 'done'}])
        with tempfile.TemporaryDirectory() as d:
            state = await run_agent('test', model, Config(data_dir=Path(d), workdir=Path(d)))
        self.assertEqual(state['status'], 'completed')
        self.assertEqual(state['iteration'], 2)
        self.assertEqual(json.loads(state['messages'][-2]['content'])['stdout'], 'hello')

    async def test_iteration_limit(self):
        call = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': '1', 'type': 'function', 'function': {'name': 'bash', 'arguments': '{"command":"true"}'}}]}
        call['_usage'] = {'prompt_tokens': 9800, 'completion_tokens': 200}
        summary = {'role': 'assistant', 'content': '已完成检查。',
                   '_usage': {'prompt_tokens': 10800, 'completion_tokens': 200}}
        events = []
        with tempfile.TemporaryDirectory() as directory:
            state = await run_agent('test', FakeModel([call, summary]),
                                    Config(max_iterations=1, workdir=Path(directory), data_dir=Path(directory)),
                                    observe=events.append)
        self.assertEqual(state['stop_reason'], 'iteration_limit')
        self.assertIn('最大执行轮数（1 轮）', state['final_answer'])
        self.assertIn(summary['content'], state['final_answer'])
        self.assertEqual([event['total_tokens'] for event in events if event.get('type') == 'model_usage'],
                         [10000, 11000])

    async def test_repeated_tool_batches_stop_without_running_the_fourth_call(self):
        class CyclingModel:
            def __init__(self):
                self.round = 0

            async def complete(self, messages, tools):
                if not tools:
                    self.final_messages = messages
                    return {'role': 'assistant', 'content': '已读取两个文件。'}
                self.round += 1
                return {'role': 'assistant', 'tool_calls': [
                    {'id': str(self.round), 'type': 'function', 'function': {
                        'name': 'read_file',
                        'arguments': json.dumps({'path': ('a.md', 'b.md')[self.round % 2]})
                    }}
                ]}

        model, events = CyclingModel(), []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.md').write_text('A')
            (root / 'b.md').write_text('B')
            state = await run_agent('read both files', model, Config(data_dir=root, workdir=root),
                                    observe=events.append)
        self.assertEqual(state['stop_reason'], 'repeated_tool_batch')
        self.assertIn('已读取两个文件。', state['final_answer'])
        self.assertEqual([e['call_id'] for e in events if e.get('type') == 'tool_start'],
                         ['1', '2', '3', '4', '5', '6'])
        self.assertEqual([e['repeats'] for e in events if e.get('type') == 'tool_loop_detected'], [3])
        self.assertEqual([call['id'] for message in model.final_messages for call in message.get('tool_calls', [])],
                         ['1', '2', '3', '4', '5', '6'])

    async def test_repeated_tool_arguments_can_return_new_results(self):
        class PollingModel:
            def __init__(self):
                self.round = 0

            async def complete(self, messages, tools):
                self.round += 1
                if self.round == 6:
                    return {'role': 'assistant', 'content': 'done'}
                if self.round == 3:
                    target.write_text('updated')
                return {'role': 'assistant', 'tool_calls': [
                    {'id': str(self.round), 'type': 'function', 'function': {
                        'name': 'read_file', 'arguments': '{"path":"note.md"}'
                    }}
                ]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'note.md'
            target.write_text('initial')
            state = await run_agent('poll note.md', PollingModel(), Config(data_dir=root, workdir=root))
        self.assertEqual(state['status'], 'completed')
        self.assertEqual([json.loads(m['content'])['text'] for m in state['messages'] if m['role'] == 'tool'],
                         ['initial', 'initial', 'updated', 'updated', 'updated'])

    async def test_execution_order_and_events(self):
        events = []
        with tempfile.TemporaryDirectory() as directory:
            state = await run_agent('test', FakeModel([{'role': 'assistant', 'content': 'done'}]),
                                    Config(data_dir=Path(directory), workdir=Path(directory)), observe=events.append)
        order = [record['node'] for record in state['node_runs']]
        self.assertEqual(order, ['start', 'prompt', 'memory', 'skills', 'tools', 'context', 'loop', 'end'])
        self.assertTrue(all(record['status'] == 'completed' for record in state['node_runs']))
        self.assertTrue(any(event.get('node') == 'llm' and event['status'] == 'completed' for event in events))
        snapshot = next(event for event in events if event.get('type') == 'trace_context')
        self.assertTrue(snapshot['system'])
        self.assertIn('kkbot 自身信息', snapshot['context'])
        self.assertTrue(any(event.get('type') == 'trace_assistant' and event['content'] == 'done' for event in events))

    async def test_trace_separates_prompt_and_actual_context(self):
        events = []
        class CapturingModel:
            async def complete(self, messages, tools):
                self.messages = messages
                return {'role': 'assistant', 'content': 'done'}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'system_prompt.md').write_text('base instructions')
            (root / 'memory.md').write_text('remember this')
            skill = root / 'skills' / 'example'
            skill.mkdir(parents=True)
            (skill / 'SKILL.md').write_text('---\ndescription: helpful skill\n---\nInstructions')
            model = CapturingModel()
            await run_agent('hello', model, Config(data_dir=root, workdir=root), observe=events.append)
        snapshot = next(event for event in events if event.get('type') == 'trace_context')
        self.assertTrue(snapshot['system'].startswith('base instructions\n\n'))
        self.assertIn('Memory:\nremember this', snapshot['context'])
        self.assertIn('list_skills', snapshot['context'])
        self.assertNotIn('helpful skill', snapshot['context'])
        self.assertEqual(model.messages[0]['content'], snapshot['system'] + '\n\n' + snapshot['context'])

    async def test_round_orchestrator_can_be_replaced(self):
        from kkbot.plugins import DEFAULT_PLUGINS
        from kkbot.plugins.base import BuiltinPlugin
        from kkbot.contracts import Result

        class CustomRound(BuiltinPlugin):
            name = 'custom-round'
            provides = ('agent.round',)

            def setup(self, ctx):
                async def plan(state):
                    return Result(set={'status': 'completed', 'final_answer': 'replacement'}, route='end')
                ctx.provide('agent.round', plan)

        plugins = tuple(p for p in DEFAULT_PLUGINS if p.name != 'round-orchestrator') + (CustomRound,)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = await run_agent('test', FakeModel([]), Config(data_dir=root, workdir=root), plugins=plugins)
        self.assertEqual(state['final_answer'], 'replacement')
        self.assertEqual(state['iteration'], 1)

    async def test_timeout_stops_running_service(self):
        class SlowModel:
            async def complete(self, messages, tools):
                await asyncio.sleep(1)
        with tempfile.TemporaryDirectory() as directory:
            state = await run_agent('test', SlowModel(), Config(data_dir=Path(directory), workdir=Path(directory), timeout_seconds=0.05))
        self.assertEqual(state['stop_reason'], 'timeout')
        self.assertEqual(state['node_runs'][-1]['status'], 'cancelled')


if __name__ == '__main__': unittest.main()
