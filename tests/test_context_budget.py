import unittest

from kkbot.plugins.context.main import ContextBudgetError, prepare_context


class ContextBudgetTests(unittest.TestCase):
    def test_removes_old_complete_turns_without_mutation(self):
        messages = [{'role': 'system', 'content': 'rules'},
                    {'role': 'user', 'content': 'x' * 400},
                    {'role': 'assistant', 'content': 'answer'},
                    {'role': 'user', 'content': 'current'}]
        prepared, stats = prepare_context(messages, [], budget=200)
        self.assertEqual([m['content'] for m in prepared], ['rules', 'current'])
        self.assertEqual(stats['removed_messages'], 2)
        self.assertEqual(len(messages), 4)

    def test_tool_rounds_stay_together_and_tool_results_are_truncated(self):
        def round_(ident):
            return [{'role': 'assistant', 'tool_calls': [{'id': ident}]},
                    {'role': 'tool', 'tool_call_id': ident, 'content': '好' * 200}]
        messages = [{'role': 'system', 'content': 'rules'}, {'role': 'user', 'content': 'current'},
                    *round_('old'), *round_('new')]
        prepared, stats = prepare_context(messages, [], budget=350, tool_limit=60)
        self.assertEqual([m.get('tool_call_id') for m in prepared if m['role'] == 'tool'], ['new'])
        self.assertEqual(stats['removed_messages'], 2)
        self.assertEqual(stats['truncated_tools'], 2)
        self.assertEqual(messages[-1]['content'], '好' * 200)

    def test_rejects_oversized_required_context(self):
        with self.assertRaises(ContextBudgetError):
            prepare_context([{'role': 'system', 'content': 'x' * 300},
                             {'role': 'user', 'content': 'current'}], [], budget=100)
