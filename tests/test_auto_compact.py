import tempfile
import unittest

from kkbot.plugins.context.main import compact_history
from kkbot.plugins.session.main import SessionStore


class Model:
    context_window = 500

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    async def complete(self, messages, tools):
        self.calls += 1
        if self.fail:
            raise RuntimeError('offline')
        return {'role': 'assistant', 'content': '用户希望继续开发项目。',
                '_usage': {'prompt_tokens': 100, 'completion_tokens': 20}}


class AutoCompactTests(unittest.IsolatedAsyncioTestCase):
    async def test_threshold_summary_and_tool_pairs(self):
        messages = [{'role': 'system', 'content': 'rules'},
                    {'role': 'user', 'content': '旧内容' * 300},
                    {'role': 'assistant', 'content': '已完成'},
                    {'role': 'user', 'content': '继续'},
                    {'role': 'assistant', 'tool_calls': [{'id': 'one'}]},
                    {'role': 'tool', 'tool_call_id': 'one', 'content': 'result'}]
        events = []
        model = Model()
        result = await compact_history(messages, [], model, events.append)
        self.assertEqual(model.calls, 1)
        self.assertEqual(result[-3:], messages[-3:])
        self.assertIn('用户希望继续', result[1]['content'])
        usage, compacted = events
        self.assertEqual((usage['type'], usage['scope'], usage['total_tokens']),
                         ('model_usage', 'context_compaction', 120))
        self.assertEqual(compacted['type'], 'context_compacted')
        self.assertEqual(len(messages), 6)
        small_model = Model()
        await compact_history(messages[:1] + messages[-3:], [], small_model)
        self.assertEqual(small_model.calls, 0)

    async def test_compacts_large_tool_round_without_splitting_latest_parallel_calls(self):
        current = {'role': 'user', 'content': 'Implement the original request'}
        old = [{'role': 'assistant', 'tool_calls': [{'id': 'old'}]},
               {'role': 'tool', 'tool_call_id': 'old', 'content': '数据' * 4000}]
        latest = [{'role': 'assistant', 'tool_calls': [{'id': 'a'}, {'id': 'b'}]},
                  {'role': 'tool', 'tool_call_id': 'a', 'content': 'result A'},
                  {'role': 'tool', 'tool_call_id': 'b', 'content': 'result B'}]
        events = []
        model = Model()
        messages = [current, *old, *latest]
        result = await compact_history(messages, [], model, events.append, budget=1600)
        self.assertEqual(result[0], current)
        self.assertEqual(result[-3:], latest)
        self.assertIn('用户希望继续', result[1]['content'])
        self.assertEqual(events[-1]['type'], 'context_compacted')
        self.assertNotIn('history', events[-1])
        self.assertEqual(await compact_history(result, [], model, events.append, budget=1600), result)
        self.assertEqual(model.calls, 1)

    async def test_failure_keeps_original(self):
        messages = [{'role': 'system', 'content': 'rules'}, {'role': 'user', 'content': 'x' * 2000},
                    {'role': 'assistant', 'content': 'ok'}, {'role': 'user', 'content': 'next'}]
        events = []
        self.assertEqual(await compact_history(messages, [], Model(fail=True), events.append), messages)
        self.assertEqual(events[0]['type'], 'context_compaction_failed')

    async def test_completed_checkpoint_reused_without_losing_later_turns(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            store.start('s', 'a', 'first', None, '')
            store.event('a', {'type': 'response', 'content': 'one'})
            store.start('s', 'b', 'second', None, '')
            checkpoint = [{'role': 'user', 'content': 'summary'}, {'role': 'assistant', 'content': 'ok'}]
            store.event('b', {'type': 'context_compacted', 'history': checkpoint})
            store.event('b', {'type': 'response', 'content': 'two'})
            store.start('s', 'c', 'third', None, '')
            self.assertEqual(store.history_before('s', 'c'), checkpoint + [
                {'role': 'user', 'content': 'second'}, {'role': 'assistant', 'content': 'two'}])
            store.event('c', {'type': 'context_compacted', 'history': [{'role': 'user', 'content': 'bad'}]})
            store.event('c', {'type': 'error', 'message': 'failed'})
            store.start('s', 'd', 'fourth', None, '')
            self.assertEqual(store.history_before('s', 'd')[0], checkpoint[0])
            store.close()

    async def test_history_is_not_silently_limited_to_twelve_turns(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            for index in range(15):
                store.start('s', str(index), f'question {index}', None, '')
                store.event(str(index), {'type': 'response', 'content': f'answer {index}'})
            store.start('s', 'next', 'next', None, '')
            self.assertEqual(len(store.history_before('s', 'next')), 30)
            store.close()

    async def test_cancelled_stream_keeps_prompt_and_partial_content(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            store.start('s', 'a', '找壁纸', None, '')
            store.event('a', {'type': 'model_delta', 'kind': 'content', 'content': '找到一些', 'iteration': 1})
            store.event('a', {'type': 'cancelled'})
            store.start('s', 'b', '继续', None, '')
            history = store.history_before('s', 'b')
            self.assertEqual(history[0]['content'], '找壁纸')
            self.assertIn('找到一些', history[1]['content'])
            self.assertIn('停止', history[1]['content'])
            store.close()
