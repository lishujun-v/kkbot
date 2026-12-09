import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.cordis import Runtime
from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.inspection import InspectionPlugin


class InspectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_catalog_includes_idle_task_plugins_and_direct_dependencies(self):
        runtime = Runtime()
        await runtime.mount(InspectionPlugin({}))
        try:
            graph = runtime.get_service('plugin.inspection')['snapshot']()['graph']
            task_plugins = {p['name']: p for p in graph['plugins'] if 'task' in p['scopes']}
            self.assertTrue({'environment', 'prompt', 'memory', 'skills', 'tools', 'bash',
                             'flow', 'model', 'loop', 'orchestrator', 'trace', 'tool-executor', 'round-orchestrator'} <= task_plugins.keys())
            edge = {'from': task_plugins['agent-strategy']['id'], 'to': task_plugins['orchestrator']['id'],
                    'service': 'node.execution'}
            self.assertIn(edge, graph['edges'])
            self.assertIn({'from': task_plugins['tool-executor']['id'], 'to': task_plugins['loop']['id'],
                           'service': 'node.tool_execution'}, graph['edges'])
            self.assertIn({'from': task_plugins['round-orchestrator']['id'], 'to': task_plugins['loop']['id'],
                           'service': 'agent.round'}, graph['edges'])
            server = {p['name']: p for p in graph['plugins'] if 'server' in p['scopes']}
            for name, service in [('inbox', 'message.inbox'), ('outbox', 'message.outbox'),
                                  ('approval', 'approval.broker'), ('question-broker', 'question.broker')]:
                self.assertIn({'from': server[name]['id'], 'to': server['message-processor']['id'],
                               'service': service}, graph['edges'])
            self.assertIn({'from': server['inbox']['id'], 'to': server['session-commands']['id'],
                           'service': 'message.inbox'}, graph['edges'])
            self.assertEqual(task_plugins['orchestrator']['status'], '任务时加载')
        finally:
            await runtime.close()

    async def test_legacy_placeholder_entries_are_not_shown_as_plugins(self):
        from kkbot.plugins.inspection.catalog import catalog
        from kkbot.plugins.settings.paths import AppPaths

        with tempfile.TemporaryDirectory() as directory:
            paths = AppPaths(Path(directory))
            paths.plugins.write_text("""plugins:
  context:
    enabled: false
    entry: kkbot.plugins.context.main:ContextPlugin
  skills:
    enabled: false
    entry: kkbot.plugins.skills.main:SkillsServicePlugin
  inbox:
    enabled: false
    entry: kkbot.plugins.inbox:InboxPlugin
""")
            with patch('kkbot.plugins.inspection.catalog.AppPaths.default', return_value=paths):
                graph = catalog({'plugins': []})
        self.assertFalse(any(p['id'].endswith(':SkillsServicePlugin')
                             for p in graph['plugins']))
        context, = [p for p in graph['plugins'] if p['name'] == 'context']
        self.assertEqual(context['scopes'], ['task'])
        inbox, = [p for p in graph['plugins'] if p['name'] == 'inbox']
        self.assertEqual(inbox['scopes'], ['server'])
        self.assertTrue(any(p['name'] == 'skills' and 'task' in p['scopes'] for p in graph['plugins']))

    async def test_task_scope_tracks_live_runtime_and_is_removed_after_run(self):
        runtime = Runtime()
        await runtime.mount(InspectionPlugin({}))
        inspection = runtime.get_service('plugin.inspection')
        started, finish = asyncio.Event(), asyncio.Event()

        class Model:
            async def complete(self, messages, tools):
                started.set()
                await finish.wait()
                return {'role': 'assistant', 'content': 'done'}

        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory)
                task = asyncio.create_task(run_agent('hello', Model(), Config(data_dir=path, workdir=path, inspection=inspection, run_id='test')))
                await asyncio.wait_for(started.wait(), 2)
                snapshot = inspection['snapshot']()
                self.assertEqual(len(snapshot['tasks']), 1)
                scope = snapshot['tasks'][0]
                self.assertEqual(scope['run_id'], 'test')
                self.assertTrue(any(p['name'] == 'orchestrator' and p['state'] == 'active' for p in scope['plugins']))
                self.assertTrue(any(e['to'] == 'orchestrator' and e['service'] == 'node.execution' for e in scope['edges']))
                finish.set()
                await task
                self.assertEqual(inspection['snapshot']()['tasks'], [])
        finally:
            await runtime.close()
