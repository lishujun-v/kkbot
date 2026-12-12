import asyncio
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from kkbot.plugins.agent.context.memory.knowledge import DATABASE
from kkbot.plugins.agent.context.memory.store import LIMITS, maintain
from kkbot.plugins.agent.service import Config, run_agent


class MemoryModel:
    def __init__(self, *actions):
        self.actions = iter(actions)
        self.system_prompts = []
        self.tool_names = set()

    async def complete(self, messages, tools):
        self.system_prompts.append(messages[0]['content'])
        self.tool_names = {tool['function']['name'] for tool in tools}
        arguments = next(self.actions, None)
        if arguments is None:
            return {'role': 'assistant', 'content': 'done'}
        assert 'memory' in self.tool_names
        return {'role': 'assistant', 'tool_calls': [{
            'id': str(len(self.system_prompts)), 'type': 'function',
            'function': {'name': 'memory', 'arguments': json.dumps(arguments)},
        }]}


class MemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_and_snapshot_across_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = Config(data_dir=root, workdir=root)
            legacy = root / 'memory.md'
            legacy.write_text('旧笔记', encoding='utf-8')
            model = MemoryModel(
                {'target': 'user', 'action': 'add', 'content': '先给结论'},
                {'target': 'knowledge', 'action': 'add', 'content': 'kkbot 使用 uv'},
                {'target': 'user', 'action': 'list'},
            )
            state = await run_agent('记住这些信息', model, config)
            self.assertEqual(state['status'], 'completed')
            self.assertEqual(len(set(model.system_prompts)), 1)
            self.assertNotIn('先给结论', model.system_prompts[0])
            results = [json.loads(m['content']) for m in state['messages'] if m['role'] == 'tool']
            self.assertTrue(results[0]['changed'])
            self.assertTrue(results[1]['changed'])
            self.assertEqual(results[2]['markdown'], '- 先给结论\n')
            self.assertTrue((root / 'memories' / DATABASE).is_file())

            model = MemoryModel(
                {'target': 'user', 'action': 'replace', 'old_text': '先给结论', 'content': '先给摘要'},
                {'target': 'knowledge', 'action': 'search', 'query': 'kkbot uv'},
                {'target': 'knowledge', 'action': 'remove', 'old_text': 'kkbot 使用 uv'},
                {'target': 'user', 'action': 'add'},
                {'target': 'user', 'action': 'search', 'query': 'kkbot'},
            )
            state = await run_agent('纠正偏好并删除项目知识', model, config)
            prompt = model.system_prompts[0]
            self.assertIn('Memory:\n旧笔记', prompt)
            self.assertIn('"user": "- 先给结论', prompt)
            self.assertNotIn('kkbot 使用 uv', prompt)
            results = [json.loads(m['content']) for m in state['messages'] if m['role'] == 'tool']
            self.assertTrue(results[0]['changed'])
            self.assertEqual(results[1]['entries'][0]['preview'], 'kkbot 使用 uv')
            self.assertTrue(results[2]['changed'])
            self.assertIn('Invalid tool arguments', results[3]['error'])
            self.assertIn('Invalid tool arguments', results[4]['error'])
            self.assertEqual(legacy.read_text(encoding='utf-8'), '旧笔记')

            child = MemoryModel()
            await run_agent('查看上下文', child, Config(data_dir=root, workdir=root, subagent_depth=1))
            self.assertIn('"user": "- 先给摘要', child.system_prompts[0])
            self.assertNotIn('kkbot 使用 uv', child.system_prompts[0])
            self.assertNotIn('memory', child.tool_names)

    async def test_concurrent_adds_keep_entries_and_reject_growth_past_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'USER.md'
            path.write_text('# 手动维护\n\n说明文字。\n', encoding='utf-8')
            await asyncio.gather(*(asyncio.to_thread(maintain, root, 'user', 'add', content=f'偏好 {i}')
                                   for i in (*range(12), 0)))
            before = path.read_text(encoding='utf-8')
            self.assertTrue(before.startswith('# 手动维护\n\n说明文字。\n'))
            self.assertEqual(set(before.splitlines()[3:]), {f'- 偏好 {i}' for i in range(12)})
            self.assertEqual(len(before.splitlines()[3:]), 12)
            with self.assertRaisesRegex(ValueError, 'Memory is full'):
                maintain(root, 'user', 'add', content='甲' * LIMITS['user'])
            with self.assertRaisesRegex(ValueError, 'one exact'):
                maintain(root, 'user', 'remove', old_text='偏好')
            self.assertEqual(path.read_text(encoding='utf-8'), before)

    async def test_legacy_import_is_atomic_and_only_runs_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / 'KNOWLEDGE.md'
            original = '# 项目约定\n\n- 旧知识\n- 旧知识\n- ' + '甲' * 3400 + '\n'
            legacy.write_text(original, encoding='utf-8')
            results = await asyncio.gather(*(
                asyncio.to_thread(maintain, root, 'knowledge', 'add',
                                  content=f'并发写入 {i}')
                for i in range(8)
            ))
            self.assertEqual(len({result['node_id'] for result in results}), 8)
            with closing(sqlite3.connect(root / DATABASE)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM nodes').fetchone()[0], 11)
            result = maintain(root, 'knowledge', 'search', query='甲甲', limit=1)['entries'][0]
            self.assertTrue(result['truncated'])
            head = maintain(root, 'knowledge', 'get', node_id=result['id'])
            tail = maintain(root, 'knowledge', 'get', node_id=result['id'], offset=head['next_offset'])
            self.assertEqual(head['node']['content'] + tail['node']['content'], '甲' * 3400)
            maintain(root, 'knowledge', 'remove', old_text='旧知识')
            self.assertEqual(maintain(root, 'knowledge', 'search', query='旧知识')['entries'], [])
            self.assertEqual(legacy.read_text(encoding='utf-8'), original)

    async def test_graph_filters_edges_and_stable_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def knowledge(action, **args):
                return maintain(root, 'knowledge', action, **args)

            build = knowledge('add', content='构建指南\n使用 uv', project='kkbot',
                              category='流程', source='README.md')['node_id']
            uv = knowledge('add', content='uv 管理依赖', project='kkbot', category='工具')['node_id']
            other = knowledge('add', content='uv 管理依赖', project='other')['node_id']
            self.assertEqual(knowledge('add', content='uv 管理依赖', project='kkbot')['node_id'], uv)
            first = knowledge('search', query='UV', project='kkbot', limit=1)
            second = knowledge('search', query='UV', project='kkbot', limit=1, after=first['next_after'])
            self.assertEqual([first['entries'][0]['id'], second['entries'][0]['id']], [build, uv])
            self.assertIsNone(second['next_after'])
            self.assertEqual(knowledge('search', query='依赖 UV', category='工具')['entries'][0]['id'], uv)
            with self.assertRaisesRegex(ValueError, 'use its node ID'):
                knowledge('remove', old_text='uv 管理依赖')

            edge = {'node_id': build, 'related_id': uv, 'relation': '依赖'}
            self.assertTrue(knowledge('link', **edge)['changed'])
            self.assertFalse(knowledge('link', **edge)['changed'])
            knowledge('link', node_id=build, related_id=other, relation='参照')
            first_neighbor = knowledge('neighbors', node_id=build, limit=1)
            self.assertEqual(first_neighbor['entries'][0]['target_id'], uv)
            second_neighbor = knowledge('neighbors', node_id=build, after=first_neighbor['next_after'])
            self.assertEqual(second_neighbor['entries'][0]['target_id'], other)
            self.assertEqual(knowledge('neighbors', node_id=uv)['entries'][0]['source_id'], build)
            self.assertTrue(knowledge('unlink', **edge)['changed'])
            self.assertEqual(knowledge('neighbors', node_id=uv)['entries'], [])
            knowledge('link', **edge)
            knowledge('replace', node_id=build, content='更新构建指南')
            self.assertEqual(knowledge('get', node_id=build)['node']['source'], 'README.md')
            self.assertEqual(knowledge('neighbors', node_id=uv)['entries'][0]['preview'], '更新构建指南')
            knowledge('remove', node_id=build)
            self.assertEqual(knowledge('neighbors', node_id=uv)['entries'], [])
            self.assertEqual(knowledge('neighbors', node_id=other)['entries'], [])
