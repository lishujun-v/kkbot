import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.tools.ask_user.main import QuestionBroker


class AskUserTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_waits_for_answer_then_continues(self):
        broker = QuestionBroker()
        events = []
        received = asyncio.Event()
        class Model:
            async def complete(self, messages, tools):
                if messages[-1]['role'] == 'tool':
                    self.answer = json.loads(messages[-1]['content'])['answer']
                    return {'role': 'assistant', 'content': '收到'}
                self.assert_tool = any(t['function']['name'] == 'ask_user' for t in tools)
                return {'role': 'assistant', 'tool_calls': [{'id': 'q1', 'type': 'function', 'function': {
                    'name': 'ask_user', 'arguments': json.dumps({'question': '选哪个？', 'type': 'single_choice', 'options': ['甲', '乙']})}}]}
        model = Model()
        def emit(event):
            events.append(event)
            if event.get('type') == 'user_question':
                received.set()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = Config(data_dir=root, workdir=root, trace_dir=root,
                            ask_user=lambda question: broker.request('run', emit, question))
            task = asyncio.create_task(run_agent('test', model, config, observe=emit))
            await asyncio.wait_for(received.wait(), 5)
            question = next(e for e in events if e.get('type') == 'user_question')
            self.assertEqual(question['question_type'], 'single_choice')
            self.assertFalse(broker.answer('other', question['request_id'], '甲'))
            self.assertFalse(broker.answer('run', question['request_id'], '无效'))
            self.assertTrue(broker.answer('run', question['request_id'], '乙'))
            self.assertEqual((await task)['final_answer'], '收到')
            self.assertTrue(model.assert_tool)
            self.assertEqual(model.answer, '乙')
            self.assertFalse(broker.pending)
            self.assertTrue(any(e.get('type') == 'tool_result' and e.get('tool') == 'ask_user' for e in events))

    async def test_answer_types_and_cancellation(self):
        for kind, options, invalid, valid in [('text', [], ' ', '回答'),
                ('select', ['a', 'b'], 'c', 'a'),
                ('multiple_choice', ['a', 'b'], ['a', 'a'], ['a', 'b'])]:
            broker = QuestionBroker()
            events = []
            task = asyncio.create_task(broker.request('run', events.append, {'question': '问题', 'type': kind, 'options': options}))
            await asyncio.sleep(0)
            request_id = events[0]['request_id']
            self.assertFalse(broker.answer('run', request_id, invalid))
            self.assertTrue(broker.answer('run', request_id, valid))
            self.assertFalse(broker.answer('run', request_id, valid))
            self.assertEqual(await task, valid)
            self.assertFalse(broker.pending)
        task = asyncio.create_task(broker.request('run', events.append, {'question': '问题', 'type': 'text'}))
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(broker.pending)
