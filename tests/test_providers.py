import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.model.diagnostics import observe_exchanges
from kkbot.plugins.model.providers import AnthropicModel, ModelOutputLimitError, OpenAICompatibleModel
from kkbot.plugins.settings.store import SettingsStore
from tests.log_helpers import capture_logs


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_trace_identifies_duplicate_model_output_after_tool_result(self):
        def response(call_id, arguments):
            return {'role': 'assistant', 'reasoning_content': 'private-thinking', 'tool_calls': [
                {'id': call_id, 'type': 'function', 'function': {'name': 'read_file', 'arguments': arguments}}
            ]}

        replies = [response('first', '{"path":"notes.md"}'), response('second', '{ "path": "notes.md" }'),
                   {'role': 'assistant', 'content': 'done'}]
        model = OpenAICompatibleModel('private-key', 'test-model', 'https://example.com/v1')
        observed = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'notes.md').write_text('private-tool-result')
            config = Config(data_dir=root, workdir=root, trace_dir=root, run_id='test-run')
            with (patch('kkbot.plugins.model.streaming.stream_openai', side_effect=replies) as stream,
                  capture_logs('kkbot.plugins.model.nodes') as logs):
                result = await run_agent('private-prompt', model, config, observe=observed.append)
            trace = [json.loads(line) for line in (root / 'sessions' / 'test-run.jsonl').read_text().splitlines()]

        exchanges = [event for event in trace if event.get('type') == 'model_exchange']
        self.assertEqual(result['final_answer'], 'done')
        self.assertEqual([event['iteration'] for event in exchanges], [1, 2, 3])
        first, second, third = exchanges
        sent_messages = stream.await_args_list[1].args[1]['messages']
        self.assertEqual(sent_messages[-1]['tool_call_id'], 'first')
        self.assertIn('private-tool-result', sent_messages[-1]['content'])
        self.assertNotEqual(first['input_sha256'], second['input_sha256'])
        self.assertEqual(first['thinking_sha256'], second['thinking_sha256'])
        self.assertEqual(first['tool_calls_sha256'], second['tool_calls_sha256'])
        self.assertEqual(second['previous_iteration'], 1)
        self.assertTrue(second['input_changed'])
        self.assertTrue(second['repeated_thinking_and_calls'])
        self.assertFalse(third['repeated_thinking_and_calls'])
        self.assertFalse(any(event.get('type') == 'model_exchange' for event in observed))
        diagnostic_logs = '\n'.join(line for line in logs.output if 'model_exchange' in line)
        self.assertIn(second['input_sha256'], diagnostic_logs)
        self.assertNotIn('private-', json.dumps(exchanges) + diagnostic_logs)
        self.assertNotIn('notes.md', json.dumps(exchanges) + diagnostic_logs)

    async def test_openai_messages_are_sanitized_without_mutating_history(self):
        messages = [{'role': 'user', 'content': [{'type': 'text', 'text': ''},
                    {'type': 'text', 'text': 'hi\ud800', '_meta': {'private': True}}], '_meta': {'x': 1}},
                    {'role': 'assistant', 'content': '', '_anthropic_blocks': [{'type': 'thinking'}],
                     'tool_calls': [{'id': 't', 'type': 'function', 'function': {'name': 'bash', 'arguments': '{}'}}]},
                    {'role': 'tool', 'tool_call_id': 't', 'content': ''}]
        response = {'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}
        with patch('kkbot.plugins.model.providers._post', return_value=response) as post:
            await OpenAICompatibleModel('k', 'm', 'https://example.com').complete(messages, [])
        sent = post.call_args.args[1]['messages']
        self.assertEqual(sent[0]['content'], [{'type': 'text', 'text': 'hi?'}])
        self.assertNotIn('_anthropic_blocks', sent[1])
        self.assertIsNone(sent[1]['content'])
        self.assertEqual(sent[2]['content'], '(empty)')
        self.assertIn('_anthropic_blocks', messages[1])
        self.assertEqual(messages[0]['content'][0]['text'], '')

    async def test_anthropic_gateway_and_versioned_base_urls(self):
        response = {'content': [{'type': 'text', 'text': 'ok'}]}
        for base, expected in (
            ('https://example.com/sit', 'https://example.com/sit/v1/messages'),
            ('https://example.com/sit/', 'https://example.com/sit/v1/messages'),
            ('https://example.com/sit/v1', 'https://example.com/sit/v1/messages'),
            ('https://example.com/sit/v1/messages', 'https://example.com/sit/v1/messages'),
        ):
            with self.subTest(base=base), patch('kkbot.plugins.model.providers._post', return_value=response) as post:
                await AnthropicModel('key', 'model', base).complete([{'role': 'user', 'content': 'hi'}], [])
                self.assertEqual(post.call_args.args[0], expected)

    async def test_anthropic_tool_roundtrip(self):
        messages = [{'role':'system','content':'rules'}, {'role':'user','content':'hi'},
                    {'role':'assistant','content':None,'tool_calls':[{'id':'t1','type':'function','function':{'name':'bash','arguments':'{"command":"pwd"}'}}]},
                    {'role':'tool','tool_call_id':'t1','content':'/tmp'}]
        tools = [{'function': {'name':'bash','description':'run','parameters':{'type':'object'}}}]
        response = {'content':[{'type':'thinking','thinking':'brief thought'},
                               {'type':'tool_use','id':'t2','name':'bash','input':{'command':'date'}}]}
        exchanges = []
        with (patch('kkbot.plugins.model.providers._post', return_value=response) as post,
              observe_exchanges(exchanges.append)):
            result = await AnthropicModel('key','model','https://example.com/v1').complete(messages, tools)
        url, body, headers = post.call_args.args
        self.assertEqual(url, 'https://example.com/v1/messages')
        self.assertEqual(body['system'], 'rules')
        self.assertEqual(body['messages'][-1]['content'][0]['tool_use_id'], 't1')
        self.assertEqual(json.loads(result['tool_calls'][0]['function']['arguments']), {'command':'date'})
        self.assertEqual(headers['anthropic-version'], '2023-06-01')
        self.assertEqual(headers['Authorization'], 'Bearer key')
        self.assertNotIn('x-api-key', headers)
        self.assertTrue(exchanges[0]['thinking_sha256'])
        self.assertTrue(exchanges[0]['tool_calls_sha256'])

    async def test_usage_and_stream_options_fallback(self):
        from kkbot.plugins.model.streaming import UnsupportedStreamOptions
        model = OpenAICompatibleModel('key', 'model', 'https://example.com/v1')
        with patch('kkbot.plugins.model.streaming.stream_openai', new_callable=AsyncMock,
                   side_effect=[UnsupportedStreamOptions(), {'role': 'assistant', 'content': 'ok'}]) as stream:
            await model.stream([], [], lambda *_: None)
        self.assertEqual(stream.await_count, 2)
        self.assertNotIn('stream_options', stream.await_args_list[1].args[1])
        response = {'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}],
                    'usage': {'prompt_tokens': 17, 'completion_tokens': 2}}
        with patch('kkbot.plugins.model.providers._post', return_value=response):
            self.assertEqual((await model.complete([], []))['_usage']['prompt_tokens'], 17)
        response = {'content': [{'type': 'text', 'text': 'ok'}], 'usage': {'input_tokens': 8, 'output_tokens': 1}}
        with patch('kkbot.plugins.model.providers._post', return_value=response):
            self.assertEqual((await AnthropicModel('k', 'm', 'https://example.com').complete([], []))['_usage']['input_tokens'], 8)

    async def test_openai_transport(self):
        with patch('kkbot.plugins.model.providers._post', return_value={'choices':[{'message':{'role':'assistant','content':'ok'}}]}) as post:
            result = await OpenAICompatibleModel('key','model','https://example.com/v1').complete([], [])
        self.assertEqual(result['content'], 'ok')
        self.assertEqual(post.call_args.args[0], 'https://example.com/v1/chat/completions')
        self.assertEqual(post.call_args.args[2]['Authorization'], 'Bearer key')
        self.assertNotIn('thinking_token_budget', post.call_args.args[1])

    async def test_openai_thinking_budget_applies_to_both_transports(self):
        model = OpenAICompatibleModel('key', 'model', 'https://example.com/v1',
                                      max_tokens=110720, thinking_token_budget=4096)
        answer = {'role': 'assistant', 'content': 'ok'}
        with patch('kkbot.plugins.model.providers._post', return_value={'choices': [{'message': answer}]}) as post:
            await model.complete([], [])
        with patch('kkbot.plugins.model.streaming.stream_openai', return_value=answer) as stream:
            await model.stream([], [], lambda *_: None)
        for body in (post.call_args.args[1], stream.await_args.args[1]):
            self.assertEqual(body['max_tokens'], 110720)
            self.assertEqual(body['thinking_token_budget'], 4096)

    async def test_reasoning_defaults_for_profiles_without_a_saved_budget(self):
        from kkbot.plugins.model import apply_reasoning_effort, create_model
        settings = {'api_key': 'key', 'model': 'gateway-model', 'base_url': 'https://example.com', 'max_tokens': 8192}
        for provider, expected in [
            ('openai', {'thinking_token_budget': 1000}),
            ('anthropic', {'thinking': {'type': 'enabled', 'budget_tokens': 1536}}),
        ]:
            with self.subTest(provider=provider):
                body = create_model(apply_reasoning_effort({**settings, 'provider': provider}, None))._body([], [])
                self.assertEqual({key: body[key] for key in expected}, expected)
        settings.update(provider='openai', base_url='https://api.openai.com/v1')
        body = create_model(apply_reasoning_effort(settings, 'ultra'))._body([], [])
        self.assertEqual(body['reasoning_effort'], 'max')
        self.assertEqual(body['max_completion_tokens'], 8192)

    async def test_only_explicit_reasoning_rejections_retry_with_provider_defaults(self):
        from kkbot.plugins.model.providers import UnsupportedReasoning, rejects_reasoning

        model = AnthropicModel('key', 'model', 'https://example.com', thinking_token_budget=1536, temperature=0.4)
        answer = {'role': 'assistant', 'content': 'ok'}
        with patch('kkbot.plugins.model.streaming.stream_anthropic', side_effect=[UnsupportedReasoning(), answer]) as stream:
            self.assertEqual((await model.stream([], [], lambda *_: None))['content'], 'ok')
        first, second = (call.args[1] for call in stream.await_args_list)
        self.assertEqual(first['thinking']['budget_tokens'], 1536)
        self.assertNotIn('temperature', first)
        self.assertNotIn('thinking', second)
        self.assertEqual(second['temperature'], 0.4)
        self.assertTrue(rejects_reasoning(422, first, 'extra inputs not permitted: thinking'))
        self.assertFalse(rejects_reasoning(422, first, 'temperature invalid'))
        self.assertFalse(rejects_reasoning(401, first, 'thinking not supported'))

    async def test_openai_truncation_reports_reasoning_and_visible_length_without_output(self):
        response = {'choices': [{'finish_reason': 'length', 'message': {
            'content': '', 'reasoning_content': 'private reasoning'}}],
            'usage': {'completion_tokens': 1268, 'completion_tokens_details': {'reasoning_tokens': 1268}}}
        model = OpenAICompatibleModel('key', 'model', 'https://example.com', max_tokens=1268,
                                      thinking_token_budget=500)
        with patch('kkbot.plugins.model.providers._post', return_value=response) as post:
            with self.assertRaises(ModelOutputLimitError) as caught:
                await model.complete([], [])
        self.assertEqual(post.call_args.args[1]['thinking_token_budget'], 500)
        error = caught.exception
        self.assertEqual(error.visible_chars, 0)
        self.assertTrue(error.reasoning_reported)
        self.assertEqual(error.reasoning_tokens, 1268)
        self.assertEqual(error.output_tokens, 1268)
        self.assertNotIn('private reasoning', str(error))


class SettingsTests(unittest.TestCase):
    def test_provider_settings_and_model_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / 'settings.yaml')
            provider = store.save_provider({'name':'gateway','provider':'openai','base_url':'https://example.com','api_key':'secret'})['providers'][0]
            ident = provider['id']
            self.assertNotIn('secret', json.dumps(provider))
            self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
            result = store.save_profile({'provider_id':ident,'model':'model'})
            self.assertEqual(store.select(result['active_profile'])['api_key'], 'secret')
            store.save_provider({'id':ident,'name':'gateway','provider':'openai','base_url':'https://example.com','api_key':''})
            with self.assertRaises(ValueError):
                store.save_provider({'id':ident,'name':'gateway','provider':'anthropic','base_url':'https://example.com','api_key':''})
            with self.assertRaises(ValueError):
                store.save_profile({'model':'missing provider'})
            with self.assertRaises(ValueError):
                store.save_provider({'name':'bad','provider':'openai','base_url':'file:///etc/passwd','api_key':'key'})
