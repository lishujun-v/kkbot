import asyncio
import json
import unittest
from unittest.mock import MagicMock, patch

from kkbot.plugins.model.diagnostics import observe_exchanges
from kkbot.plugins.model.streaming import stream_anthropic, stream_openai
from kkbot.plugins.model.providers import AnthropicModel, OpenAICompatibleModel


async def feed(events):
    for event in events:
        yield event
        await asyncio.sleep(0)


class ModelStreamingTests(unittest.IsolatedAsyncioTestCase):
    def test_switching_anthropic_models_preserves_tool_pairs_without_reusing_thinking_signatures(self):
        original = AnthropicModel('key', 'original', 'https://example.com/v1')
        next_model = AnthropicModel('key', 'next', 'https://example.com/v1')
        tool = {'id': 'call', 'function': {'name': 'read_file', 'arguments': '{"path":"note.md"}'}}
        history = [
            {'role': 'user', 'content': 'Inspect the note'},
            {'role': 'assistant', 'content': None, 'tool_calls': [tool], '_model_source': original.source,
             '_anthropic_blocks': [{'type': 'thinking', 'thinking': 'text', 'signature': 'signed'},
                                   {'type': 'tool_use', 'id': 'call', 'name': 'read_file', 'input': {'path': 'note.md'}}]},
            {'role': 'tool', 'tool_call_id': 'call', 'content': 'verified'},
        ]
        self.assertEqual(original._body(history, [])['messages'][1]['content'][0]['signature'], 'signed')
        switched = next_model._body(history, [])['messages']
        self.assertEqual(switched[1]['content'], [history[1]['_anthropic_blocks'][1]])
        self.assertEqual(switched[2]['content'], [{'type': 'tool_result', 'tool_use_id': 'call', 'content': 'verified'}])

    async def test_timeout_retries_request_without_executing_partial_tool_call(self):
        from types import SimpleNamespace
        from kkbot.plugins.model.nodes import create_nodes

        class Model:
            calls = 0

            async def stream(self, messages, tools, emit):
                self.calls += 1
                if self.calls == 1:
                    emit('tool_call', '')
                    raise TimeoutError('stream stalled')
                return {'role': 'assistant', 'content': '继续处理'}

        async def prepare(messages, tools, **kwargs):
            return messages

        events = []
        model = Model()
        node = create_nodes(SimpleNamespace(emit=events.append), model, prepare)['llm']
        state = {'messages': [{'role': 'user', 'content': '继续'}], 'tools': [],
                 'iteration': 1, 'agent_mode': 'plan'}
        with patch('kkbot.plugins.model.retry.asyncio.sleep', new=unittest.mock.AsyncMock()):
            result = await node(state)
        self.assertEqual(model.calls, 2)
        self.assertEqual(result.set['last_model_result']['content'], '继续处理')
        self.assertEqual(sum(e.get('type') == 'model_retry' for e in events), 1)
        self.assertFalse(result.set['last_model_result'].get('tool_calls'))

    async def test_timeout_retry_is_bounded_and_cancellation_propagates(self):
        from kkbot.plugins.model.retry import request_with_retry
        request = unittest.mock.AsyncMock(side_effect=TimeoutError('still stalled'))
        with patch('kkbot.plugins.model.retry.asyncio.sleep', new=unittest.mock.AsyncMock()):
            with self.assertRaisesRegex(TimeoutError, 'still stalled'):
                await request_with_retry(request)
        self.assertEqual(request.await_count, 2)
        request = unittest.mock.AsyncMock(side_effect=asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await request_with_retry(request)
        self.assertEqual(request.await_count, 1)

    async def test_thinking_only_reply_retries_via_completion_with_existing_tool_result(self):
        from types import SimpleNamespace
        from kkbot.plugins.model.nodes import create_nodes

        chunks = [{'choices': [{'delta': {'reasoning_content': 'upstream error'}, 'finish_reason': 'stop'}]},
                  '[DONE]']
        messages = [
            {'role': 'system', 'content': 'Follow the current plan step.'},
            {'role': 'user', 'content': 'Inspect the project'},
            {'role': 'assistant', 'content': None, 'tool_calls': [
                {'id': 'previous', 'type': 'function', 'function': {'name': 'read_file', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'previous', 'content': 'verified'},
        ]
        next_call = {'id': 'next', 'type': 'function', 'function': {'name': 'read_file', 'arguments': '{}'}}
        tools = [{'type': 'function', 'function': {'name': 'read_file'}}]
        model = OpenAICompatibleModel('key', 'model', 'https://example.com/v1')
        events = []

        async def prepare(messages, tools, **kwargs):
            return messages

        node = create_nodes(SimpleNamespace(emit=events.append), model, prepare)['llm']
        with (patch('kkbot.plugins.model.streaming._events', return_value=feed(chunks)) as stream,
              patch('kkbot.plugins.model.providers._post', return_value={'choices': [
                  {'message': {'role': 'assistant', 'content': None, 'tool_calls': [next_call]}}]}) as complete):
            result = await node({'messages': messages, 'tools': tools, 'iteration': 30, 'plan_step_id': 'inspect'})

        stream.assert_called_once()
        complete.assert_called_once()
        body = complete.call_args.args[1]
        self.assertNotIn('stream', body)
        self.assertEqual(body['tools'], tools)
        self.assertEqual(body['messages'][1:], messages[1:])
        self.assertIn('符合当前任务格式', body['messages'][0]['content'])
        self.assertEqual(messages[0]['content'], 'Follow the current plan step.')
        self.assertEqual(result.append['messages'][0]['tool_calls'], [next_call])
        self.assertEqual(sum(e['type'] == 'model_retry' for e in events), 1)
        self.assertTrue([e for e in events if e['type'] == 'model_exchange'][-1]['input_changed'])

    async def test_silent_stream_is_cancelled_and_retried_only_once(self):
        from types import SimpleNamespace
        from kkbot.plugins.model.nodes import create_nodes

        class Model:
            calls = 0
            cancelled = 0

            async def stream(self, messages, tools, emit):
                self.calls += 1
                if self.calls == 1:
                    emit('content', ' ')
                    try:
                        await asyncio.Future()
                    finally:
                        self.cancelled += 1
                return {'role': 'assistant', 'content': ''}

        async def prepare(messages, tools):
            return messages

        model = Model()
        events = []
        node = create_nodes(SimpleNamespace(emit=events.append), model, prepare)['llm']
        with (patch.dict('os.environ', {'KKBOT_MODEL_FIRST_OUTPUT_TIMEOUT_SECONDS': '0.01'}),
              patch('kkbot.plugins.model.retry.asyncio.sleep', new=unittest.mock.AsyncMock())):
            result = await node({'messages': [], 'tools': [], 'iteration': 1})
        self.assertEqual(model.calls, 2)
        self.assertEqual(model.cancelled, 1)
        self.assertEqual(sum(e.get('type') == 'model_retry' for e in events), 1)
        self.assertIn('重试后仍未产生答案', result.set['last_model_result']['error'])

    async def test_first_output_deadline_stops_on_thinking_or_tool_signal(self):
        from kkbot.plugins.model.streaming import stream_with_first_output_timeout

        for kind, content in [('thinking', '思考'), ('tool_call', '')]:
            with self.subTest(kind=kind):
                async def stream(emit):
                    emit(kind, content)
                    await asyncio.sleep(0.03)
                    return 'ok'

                emitted = []
                with patch.dict('os.environ', {'KKBOT_MODEL_FIRST_OUTPUT_TIMEOUT_SECONDS': '0.01'}):
                    result = await stream_with_first_output_timeout(
                        stream, lambda *delta: emitted.append(delta))
                self.assertEqual(result, 'ok')
                self.assertEqual(emitted, [(kind, content)])

    async def test_stream_idle_timeout_is_configurable_and_bounded(self):
        from kkbot.plugins.model.streaming import stream_idle_timeout
        with patch.dict('os.environ', {'KKBOT_MODEL_IDLE_TIMEOUT_SECONDS': '240'}):
            self.assertEqual(stream_idle_timeout(), 240)
        with patch.dict('os.environ', {'KKBOT_MODEL_IDLE_TIMEOUT_SECONDS': 'nan'}):
            self.assertEqual(stream_idle_timeout(), 120)
        with patch.dict('os.environ', {'KKBOT_MODEL_IDLE_TIMEOUT_SECONDS': '9000'}):
            self.assertEqual(stream_idle_timeout(), 3600)

    async def test_stream_timeout_is_reported_as_timeout(self):
        from kkbot.plugins.model.streaming import _events
        from unittest.mock import MagicMock
        session = MagicMock()
        session.__aenter__ = unittest.mock.AsyncMock(side_effect=TimeoutError())
        session.__aexit__ = unittest.mock.AsyncMock()
        with patch('kkbot.plugins.model.streaming.aiohttp.ClientSession', return_value=session):
            with self.assertRaisesRegex(TimeoutError, '流式响应超时'):
                await anext(_events('https://example.com', {}, {}))

    async def test_openai_deltas_and_fragmented_tool_call(self):
        events = [
            {'choices': [{'delta': {'reasoning_content': '思'}, 'index': 0}]},
            {'choices': [{'delta': {'reasoning_content': '考', 'content': '先'}, 'index': 0}]},
            {'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 'call', 'function': {'name': 'bash', 'arguments': '{"command":'}}]}, 'index': 0}]},
            {'choices': [{'delta': {'tool_calls': [{'index': 0, 'function': {'arguments': '"pwd"}'}}]}, 'finish_reason': 'tool_calls', 'index': 0}]},
            '[DONE]']
        emitted = []
        with patch('kkbot.plugins.model.streaming._events', return_value=feed(events)):
            result = await stream_openai('', {}, {}, lambda kind, text: emitted.append((kind, text)))
        self.assertEqual(emitted, [('thinking', '思'), ('thinking', '考'), ('content', '先'), ('tool_call', '')])
        self.assertEqual(json.loads(result['tool_calls'][0]['function']['arguments']), {'command': 'pwd'})
        self.assertEqual(result['reasoning_content'], '思考')

    async def test_each_openai_round_reads_its_own_sse_response_and_sends_tool_result(self):
        def session_for(response_id, call_id):
            session = MagicMock()
            session.__aenter__.return_value = session
            reply = session.post.return_value.__aenter__.return_value
            reply.status = 200
            reply.content_type = 'text/event-stream'
            delta = {'reasoning_content': 'Checking available commands.',
                     'tool_calls': [{'index': 0, 'id': call_id, 'function': {
                         'name': 'bash', 'arguments': '{"command":"command -v example"}'}}]}
            chunk = {'id': response_id, 'choices': [{'delta': delta, 'finish_reason': 'tool_calls'}]}
            reply.content = feed([f'data: {json.dumps(chunk)}\n'.encode(), b'\n', b'data: [DONE]\n', b'\n'])
            return session

        first_http = session_for('response-1', 'call-1')
        second_http = session_for('response-2', 'call-2')
        model = OpenAICompatibleModel('key', 'model', 'https://example.com/v1')
        messages = [{'role': 'user', 'content': 'Find the command'}]
        result = {'role': 'tool', 'tool_call_id': 'call-1', 'content': '{"exit_code":1}'}
        exchanges = []
        second_deltas = []
        with (patch('kkbot.plugins.model.streaming.aiohttp.ClientSession',
                    side_effect=[first_http, second_http]),
              observe_exchanges(exchanges.append)):
            first = await model.stream(messages, [], lambda *_: None)
            second = await model.stream([*messages, first, result], [],
                                        lambda kind, value: second_deltas.append((kind, value)))
        first_http.post.assert_called_once()
        second_http.post.assert_called_once()
        self.assertEqual(second_http.post.call_args.kwargs['json']['messages'][-1], result)
        self.assertEqual(second_deltas, [('thinking', first['reasoning_content']), ('tool_call', '')])
        self.assertEqual(second['tool_calls'][0]['id'], 'call-2')
        self.assertNotIn('_provider_response_id', second)
        a, b = exchanges
        for key in ('thinking_sha256', 'tool_calls_sha256'):
            self.assertTrue(a[key])
            self.assertEqual(a[key], b[key])
        for key in ('input_sha256', 'provider_response_id_sha256', 'tool_call_ids_sha256'):
            self.assertTrue(a[key])
            self.assertTrue(b[key])
            self.assertNotEqual(a[key], b[key])

    async def test_anthropic_thinking_signature_and_tool_roundtrip(self):
        events = [
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'thinking', 'thinking': ''}},
            {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'thinking_delta', 'thinking': '考虑'}},
            {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'signature_delta', 'signature': 'signed'}},
            {'type': 'content_block_start', 'index': 1, 'content_block': {'type': 'tool_use', 'id': 't', 'name': 'bash', 'input': {}}},
            {'type': 'content_block_delta', 'index': 1, 'delta': {'type': 'input_json_delta', 'partial_json': '{"command":"pwd"}'}},
            {'type': 'message_stop'}]
        emitted = []
        with patch('kkbot.plugins.model.streaming._events', return_value=feed(events)):
            result = await stream_anthropic('', {}, {}, lambda kind, text: emitted.append((kind, text)))
        self.assertEqual(emitted, [('thinking', '考虑'), ('tool_call', '')])
        self.assertEqual(result['_anthropic_blocks'][0]['signature'], 'signed')
        messages = [{'role': 'user', 'content': 'hi'}, result,
                    {'role': 'tool', 'tool_call_id': 't', 'content': 'ok'}]
        body = AnthropicModel('k', 'm', 'https://example.com')._body(messages, [])
        self.assertEqual(body['messages'][1]['content'][0]['signature'], 'signed')
        self.assertEqual(body['messages'][2]['content'][0]['tool_use_id'], 't')

    async def test_tool_signal_arrives_before_arguments_finish(self):
        ready = asyncio.Event()
        release = asyncio.Event()
        async def chunks():
            yield {'choices': [{'delta': {'content': '继续'}, 'index': 0}]}
            yield {'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 'x', 'function': {'name': 'bash'}}]}, 'index': 0}]}
            ready.set()
            await release.wait()
            yield {'choices': [{'delta': {'tool_calls': [{'index': 0, 'function': {'arguments': '{}'}}]}, 'finish_reason': 'tool_calls'}]}
            yield '[DONE]'
        emitted = []
        with patch('kkbot.plugins.model.streaming._events', return_value=chunks()):
            task = asyncio.create_task(stream_openai('', {}, {}, lambda kind, text: emitted.append((kind, text))))
            await ready.wait()
            self.assertEqual(emitted, [('content', '继续'), ('tool_call', '')])
            self.assertFalse(task.done())
            release.set()
            await task

    async def test_usage_in_openai_and_anthropic_streams(self):
        events = [{'choices': [{'index': 0, 'delta': {'content': 'ok'}, 'finish_reason': 'stop'}]},
                  {'choices': [], 'usage': {'prompt_tokens': 120, 'completion_tokens': 4}}, '[DONE]']
        with patch('kkbot.plugins.model.streaming._events', return_value=feed(events)):
            result = await stream_openai('', {}, {}, lambda *_: None)
        self.assertEqual(result['_usage']['prompt_tokens'], 120)
        events = [{'type': 'message_start', 'message': {'usage': {'input_tokens': 10, 'cache_read_input_tokens': 90}}},
                  {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': 'ok'}},
                  {'type': 'message_delta', 'usage': {'output_tokens': 4}, 'delta': {'stop_reason': 'end_turn'}},
                  {'type': 'message_stop'}]
        with patch('kkbot.plugins.model.streaming._events', return_value=feed(events)):
            result = await stream_anthropic('', {}, {}, lambda *_: None)
        self.assertEqual(result['_usage'], {'input_tokens': 10, 'cache_read_input_tokens': 90, 'output_tokens': 4})

    async def test_truncated_stream_is_error(self):
        with patch('kkbot.plugins.model.streaming._events', return_value=feed([{'choices': [{'delta': {'content': 'partial'}}]}])):
            with self.assertRaisesRegex(RuntimeError, '中断'):
                await stream_openai('', {}, {}, lambda *_: None)

    async def test_output_limit_does_not_execute_partial_tool_calls(self):
        events = [{'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 'x', 'function': {'name': 'bash', 'arguments': '{'}}]}, 'finish_reason': 'length'}]}]
        with patch('kkbot.plugins.model.streaming._events', return_value=feed(events)):
            with self.assertRaisesRegex(RuntimeError, 'max_tokens'):
                await stream_openai('', {}, {}, lambda *_: None)
        events = [{'type': 'message_delta', 'delta': {'stop_reason': 'max_tokens'}}, {'type': 'message_stop'}]
        with patch('kkbot.plugins.model.streaming._events', return_value=feed(events)):
            with self.assertRaisesRegex(RuntimeError, 'max_tokens'):
                await stream_anthropic('', {}, {}, lambda *_: None)
