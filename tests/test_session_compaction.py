"""Batch budget and diagnostics for the manual /compact command."""
import asyncio
import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from kkbot.plugins.agent.context import estimate_tokens
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.sessions.commands import compact as compact_module
from kkbot.plugins.sessions.commands import main as commands_main
from kkbot.plugins.sessions.commands.compact import (BATCH_TIMEOUT_SECONDS, CompactTimeoutError,
                                                     SUMMARY_THINKING_LIMIT, summarize_earlier)
from kkbot.plugins.sessions.commands.main import COMPACTION_TIMEOUT_SECONDS, SessionCommandsPlugin
from kkbot.plugins.session import SessionStore
from kkbot.plugins.settings.store import SettingsStore
from tests.model_helpers import configure_model

# 足够大的历史，保证 _split_evidence 至少切成两批
EARLIER = [{'role': 'user', 'content': ('中文 "引号" \\路径\n' * 2800)},
           {'role': 'assistant', 'content': 'Use staging.'}]
LATEST = [{'role': 'user', 'content': 'Next question'},
          {'role': 'assistant', 'content': 'Next answer'}]


class HangingModel:
    """从第 hang_at 批开始卡住，用来触发批内超时。"""

    def __init__(self, hang_at=1):
        self.hang_at, self.calls = hang_at, 0

    async def complete(self, messages, tools):
        self.calls += 1
        if self.calls >= self.hang_at:
            await asyncio.sleep(30)
        return {'content': f'Staging {self.calls}'}


class Inbox:
    @contextlib.asynccontextmanager
    async def maintain_session(self, session_id):
        yield


class BatchTimeoutTests(unittest.TestCase):
    def run_summary(self, hang_at):
        events, model = [], HangingModel(hang_at)

        async def progress(**event):
            events.append(event)

        with patch.object(compact_module, 'BATCH_TIMEOUT_SECONDS', 0.05):
            with self.assertRaises(CompactTimeoutError) as caught:
                asyncio.run(summarize_earlier(EARLIER + LATEST, lambda max_tokens: model,
                                              window=8192, max_output=2048, progress=progress))
        total = next(event['total'] for event in events if event['phase'] == 'summarizing')
        return caught.exception, total, model

    def test_stalled_batch_reports_its_index_and_stays_a_timeout(self):
        self.assertGreater(BATCH_TIMEOUT_SECONDS, 0)
        error, total, model = self.run_summary(hang_at=1)
        self.assertGreaterEqual(total, 2)
        self.assertEqual((error.batch, error.total, error.timeout), (1, total, 0.05))
        self.assertIn(f'第 1/{total} 批', str(error))
        # 命令层依赖 TimeoutError 分类，不能改成普通 RuntimeError
        self.assertIsInstance(error, TimeoutError)
        self.assertEqual(model.calls, 1)

    def test_timeout_reports_the_batch_that_stalled_not_the_first_one(self):
        error, total, model = self.run_summary(hang_at=2)
        self.assertEqual(error.batch, 2)
        self.assertEqual(model.calls, 2)

    def test_compaction_never_relies_on_a_fixed_short_total_budget(self):
        # 120 秒总预算会让多批次压缩必然超时：整体预算必须远大于单批预算。
        self.assertGreater(COMPACTION_TIMEOUT_SECONDS, BATCH_TIMEOUT_SECONDS * 10)


class ThinkingBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.paths = initialize(AppPaths(root / '.kkbot'), legacy_data=root / 'missing')
        self.sessions = SessionStore(self.paths.workspace)
        self.addCleanup(self.sessions.close)
        self.project = self.sessions.add_project(self.tmp.name)
        self.turns = 0

    def new_session(self):
        """每个断言都用未压缩过的会话，避免命中上一次写入的压缩检查点。"""
        session_id = self.sessions.create_session(self.project['id'])['id']
        self.turns += 1
        for run, prompt, answer in [(f'old-{self.turns}', '旧问题', '旧回答。' * 300),
                                    (f'latest-{self.turns}', '新问题', '新回答')]:
            self.sessions.start(session_id, run, prompt, None, self.tmp.name)
            self.sessions.event(run, {'type': 'response', 'content': answer})
        return session_id

    def plugin(self, profile):
        settings = SettingsStore(self.paths.settings)
        created = configure_model(settings, {'provider': 'openai', 'model': 'test',
                                             'base_url': 'http://local/v1', 'api_key': 'test'})['profiles'][0]
        settings.save_profile({'id': created['id'], 'provider_id': created['provider_id'],
                               'model': created['model'], 'context_window': 32768,
                               'max_tokens': 110720, **profile})
        requested = []

        class Model:
            async def complete(self, messages, tools):
                return {'content': '已总结早期讨论。'}

        def model_factory(selected):
            requested.append(selected)
            return Model()

        plugin = SessionCommandsPlugin({}, sessions=self.sessions, settings=settings,
                                       model_factory=model_factory)
        return plugin, requested

    def compact(self, profile):
        plugin, requested = self.plugin(profile)
        result = asyncio.run(plugin.compact(self.new_session(), None))
        return result, requested

    def test_model_without_thinking_option_still_gets_the_summary_cap(self):
        result, requested = self.compact({})
        self.assertEqual(result['message'], '已压缩会话上下文')
        self.assertEqual([call['thinking_token_budget'] for call in requested], [SUMMARY_THINKING_LIMIT])
        self.assertEqual(requested[0]['max_tokens'], 3072 + SUMMARY_THINKING_LIMIT)

    def test_configured_thinking_budget_is_capped_and_respected(self):
        _, requested = self.compact({'thinking_token_budget': 4096})
        self.assertEqual(requested[0]['thinking_token_budget'], SUMMARY_THINKING_LIMIT)
        _, requested = self.compact({'thinking_token_budget': 300})
        self.assertEqual(requested[0]['thinking_token_budget'], 300)
        self.assertEqual(requested[0]['max_tokens'], 3072 + 300)


class TimeoutMessageTests(unittest.TestCase):
    def setUp(self):
        self.plugin = SessionCommandsPlugin({}, sessions=None, settings=None, model_factory=None)

    def execute(self, error):
        self.plugin.compact = AsyncMock(side_effect=error)
        return asyncio.run(self.plugin.execute('compact', 'session', None, Inbox(), None))

    def test_batch_timeout_message_names_the_batch_and_budget(self):
        result, status = self.execute(CompactTimeoutError(4, 7, 90))
        self.assertEqual(status, 504)
        self.assertEqual(result['error'], '压缩超时（第 4/7 批，单批 90 秒），已保留原有上下文')

    def test_overall_timeout_message_is_distinguishable(self):
        result, status = self.execute(TimeoutError())
        self.assertEqual(status, 504)
        self.assertIn(f'整体超过 {COMPACTION_TIMEOUT_SECONDS // 60} 分钟', result['error'])
        self.assertNotIn('批', result['error'])


class OverallBudgetTests(unittest.TestCase):
    """整体预算在某一批内到期时，不能被误报成单批超时。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = initialize(AppPaths(root / '.kkbot'), legacy_data=root / 'missing')
        self.sessions = SessionStore(paths.workspace)
        self.addCleanup(self.sessions.close)
        session_id = self.sessions.create_session(self.sessions.add_project(tmp.name)['id'])['id']
        for run, prompt, answer in [('old', '旧问题', '旧回答。' * 300), ('latest', '新问题', '新回答')]:
            self.sessions.start(session_id, run, prompt, None, tmp.name)
            self.sessions.event(run, {'type': 'response', 'content': answer})
        self.session_id = session_id

        settings = SettingsStore(paths.settings)
        created = configure_model(settings, {'provider': 'openai', 'model': 'test',
                                             'base_url': 'http://local/v1', 'api_key': 'test'})['profiles'][0]
        settings.save_profile({'id': created['id'], 'provider_id': created['provider_id'],
                               'model': created['model'], 'context_window': 32768, 'max_tokens': 110720})

        class SlowModel:
            async def complete(self, messages, tools):
                await asyncio.sleep(30)
                return {'content': 'x'}

        self.plugin = SessionCommandsPlugin({}, sessions=self.sessions, settings=settings,
                                            model_factory=lambda selected: SlowModel())

    def test_overall_budget_expiry_is_not_reported_as_a_batch_timeout(self):
        with patch.object(commands_main, 'COMPACTION_TIMEOUT_SECONDS', 0.2):
            result, status = asyncio.run(self.plugin.execute('compact', self.session_id, None, Inbox(), None))
        self.assertEqual(status, 504)
        self.assertIn('整体超过', result['error'])
        self.assertNotIn('单批', result['error'])


class HistorySafetyTests(unittest.TestCase):
    def test_timeout_keeps_the_original_history(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = initialize(AppPaths(root / '.kkbot'), legacy_data=root / 'missing')
        sessions = SessionStore(paths.workspace)
        self.addCleanup(sessions.close)
        project = sessions.add_project(tmp.name)
        session_id = sessions.create_session(project['id'])['id']
        for run, prompt, answer in [('old', '旧问题', '旧回答。' * 300), ('latest', '新问题', '新回答')]:
            sessions.start(session_id, run, prompt, None, tmp.name)
            sessions.event(run, {'type': 'response', 'content': answer})
        before = sessions.compaction_source(session_id)[1]

        settings = SettingsStore(paths.settings)
        created = configure_model(settings, {'provider': 'openai', 'model': 'test',
                                             'base_url': 'http://local/v1', 'api_key': 'test'})['profiles'][0]
        settings.save_profile({'id': created['id'], 'provider_id': created['provider_id'],
                               'model': created['model'], 'context_window': 32768, 'max_tokens': 110720})
        plugin = SessionCommandsPlugin({}, sessions=sessions, settings=settings,
                                       model_factory=lambda selected: HangingModel(1))
        with patch.object(compact_module, 'BATCH_TIMEOUT_SECONDS', 0.05):
            result, status = asyncio.run(plugin.execute('compact', session_id, None, Inbox(), None))
        self.assertEqual(status, 504)
        self.assertIn('已保留原有上下文', result['error'])
        self.assertEqual(sessions.compaction_source(session_id)[1], before)
        self.assertGreater(estimate_tokens(before), 0)


class ContextEstimateTests(unittest.TestCase):
    """/compact 之后，上下文占用指示器要能立刻拿到压缩后的估算值。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        paths = initialize(AppPaths(self.root / '.kkbot'), legacy_data=self.root / 'missing')
        self.sessions = SessionStore(paths.workspace)
        self.addCleanup(self.sessions.close)
        self.session_id = self.sessions.create_session(self.sessions.add_project(str(self.root))['id'])['id']
        for run, prompt, answer in [('old', '旧问题', '旧回答。' * 300), ('latest', '新问题', '新回答')]:
            self.sessions.start(self.session_id, run, prompt, None, str(self.root))
            self.sessions.event(run, {'type': 'response', 'content': answer})

        settings = SettingsStore(paths.settings)
        created = configure_model(settings, {'provider': 'openai', 'model': 'test',
                                             'base_url': 'http://local/v1', 'api_key': 'test'})['profiles'][0]
        settings.save_profile({'id': created['id'], 'provider_id': created['provider_id'],
                               'model': created['model'], 'context_window': 32768, 'max_tokens': 110720})

        class SummaryModel:
            async def complete(self, messages, tools):
                return {'content': '已总结早期讨论。'}

        self.plugin = SessionCommandsPlugin({}, sessions=self.sessions, settings=settings,
                                            model_factory=lambda selected: SummaryModel())

    def test_session_without_a_checkpoint_has_no_estimate(self):
        self.assertIsNone(self.sessions.get(self.session_id)['context_estimate'])

    def test_compact_publishes_the_estimate_to_the_session_payload(self):
        result = asyncio.run(self.plugin.compact(self.session_id, None))
        self.assertEqual(result['message'], '已压缩会话上下文')
        # 前端拿不到新的 model_usage 事件，只能靠这个估算值刷新指示器。
        self.assertEqual(result['context_estimate']['tokens'], result['after_tokens'])
        self.assertEqual(self.sessions.get(self.session_id)['context_estimate'], result['context_estimate'])

    def test_real_usage_after_the_checkpoint_replaces_the_estimate(self):
        asyncio.run(self.plugin.compact(self.session_id, None))
        self.sessions.start(self.session_id, 'next', '继续', None, str(self.root))
        self.sessions.event('next', {'type': 'model_usage', 'input_tokens': 1234, 'context_window': 32768})
        self.assertIsNone(self.sessions.get(self.session_id)['context_estimate'])

    def test_summary_call_usage_does_not_replace_the_estimate(self):
        asyncio.run(self.plugin.compact(self.session_id, None))
        self.sessions.start(self.session_id, 'next', '继续', None, str(self.root))
        self.sessions.event('next', {'type': 'model_usage', 'scope': 'context_compaction', 'input_tokens': 999})
        self.assertIsNotNone(self.sessions.get(self.session_id)['context_estimate'])
