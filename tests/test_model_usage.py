import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from kkbot.plugins.model.nodes import create_nodes, usage_event


class ModelUsageTests(unittest.IsolatedAsyncioTestCase):
    def test_cached_anthropic_and_unknown_window(self):
        model = SimpleNamespace(model='test', context_window=200)
        event = usage_event({'input_tokens': 10, 'cache_read_input_tokens': 80,
                             'cache_creation_input_tokens': 10, 'output_tokens': 5}, model, 2)
        self.assertEqual((event['input_tokens'], event['context_percent']), (100, 50))
        self.assertEqual(event['total_tokens'], 105)
        model.context_window = None
        self.assertIsNone(usage_event({'prompt_tokens': 50}, model, 1)['context_percent'])
        self.assertIsNone(usage_event({}, model, 1)['input_tokens'])
        self.assertIsNone(usage_event({'prompt_tokens': 50}, model, 1)['total_tokens'])

    async def test_usage_is_emitted_without_polluting_history(self):
        model = SimpleNamespace(model='test', context_window=1000,
            complete=AsyncMock(return_value={'role': 'assistant', 'content': 'ok',
                '_usage': {'prompt_tokens': 700, 'completion_tokens': 20, 'total_tokens': 725}}))
        events = []
        config = SimpleNamespace(emit=events.append)
        node = create_nodes(config, model, prepare=AsyncMock(return_value=[]))['llm']
        result = await node({'messages': [], 'tools': [], 'iteration': 2})
        usage = next(e for e in events if e['type'] == 'model_usage')
        self.assertEqual((usage['context_percent'], usage['output_tokens']), (70, 20))
        self.assertEqual(usage['total_tokens'], 725)
        self.assertNotIn('_usage', result.set['last_model_result'])
