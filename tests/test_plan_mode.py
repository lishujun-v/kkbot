import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from kkbot.plugins.agent.planner.main import validate_plan
from kkbot.plugins.agent.service import Config, run_agent


class PlanModel:
    def __init__(self, answers):
        self.answers = iter(answers)
        self.calls = []

    async def complete(self, messages, tools):
        self.calls.append((messages, tools))
        return {'role': 'assistant', 'content': next(self.answers)}


class PlanTests(unittest.IsolatedAsyncioTestCase):
    def test_graph_validation_and_order(self):
        steps = [{'id': 'b', 'title': 'B', 'goal': 'B', 'depends_on': ['a']},
                 {'id': 'a', 'title': 'A', 'goal': 'A', 'depends_on': []}]
        self.assertEqual([s['id'] for s in validate_plan({'steps': steps})], ['a', 'b'])
        steps[1]['depends_on'] = ['b']
        with self.assertRaises(ValueError):
            validate_plan({'steps': steps})
        steps[1]['depends_on'] = ['missing']
        with self.assertRaises(ValueError):
            validate_plan({'steps': steps})

    async def run_plan(self, answers):
        events = []
        with tempfile.TemporaryDirectory() as directory:
            config = Config(data_dir=Path(directory), workdir=Path(directory), agent_mode='plan')
            model = PlanModel(answers)
            result = await run_agent('test', model, config, observe=events.append)
        return result, events, model

    async def test_plan_executes_and_checkpoints_steps(self):
        plan = {'steps': [{'id': 'a', 'title': 'First', 'goal': 'Do A', 'depends_on': []},
                          {'id': 'b', 'title': 'Second', 'goal': 'Do B', 'depends_on': ['a']}]}
        result, events, model = await self.run_plan([json.dumps(plan),
            '{"status":"completed","summary":"A done"}',
            '{"status":"completed","summary":"B done"}', 'Final answer'])
        self.assertEqual(result['final_answer'], 'Final answer')
        self.assertEqual([(e['step_id'], e['status']) for e in events if e.get('type') == 'plan_step'],
                         [('a', 'running'), ('a', 'completed'), ('b', 'running'), ('b', 'completed')])
        self.assertEqual([json.loads(e['answer'])['summary'] for e in events
                          if e.get('type') == 'plan_step_report'], ['A done', 'B done'])
        self.assertEqual(sum(e.get('type') == 'round_checkpoint' for e in events), 2)
        self.assertEqual(len(model.calls), 4)

    async def test_large_step_transcript_stays_local_and_next_step_gets_handoff(self):
        plan = {'steps': [{'id': 'a', 'title': 'Read', 'goal': 'Inspect', 'depends_on': []},
                          {'id': 'b', 'title': 'Use', 'goal': 'Continue', 'depends_on': ['a']}]}
        raw = 'raw tool evidence ' * 500
        class LongStepModel(PlanModel):
            async def complete(self, messages, tools):
                if messages[0]['content'].startswith('Summarize the earlier conversation'):
                    return {'role': 'assistant', 'content': 'Inspected note.md.'}
                if tools and len(self.calls) in (1, 2, 3):
                    ident = str(len(self.calls))
                    self.calls.append((messages, tools))
                    return {'role': 'assistant', 'tool_calls': [{'id': ident, 'type': 'function',
                            'function': {'name': 'read_file', 'arguments': '{"path":"note.md"}'}}]}
                return await super().complete(messages, tools)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'note.md').write_text(raw)
            model = LongStepModel([json.dumps(plan), '{"status":"completed","summary":"verified note.md"}',
                                   '{"status":"completed","summary":"done"}', 'final'])
            events = []
            result = await run_agent('original goal', model, Config(data_dir=root, workdir=root,
                agent_mode='plan', context_max_bytes=20000), observe=events.append)
        self.assertEqual(result['status'], 'completed')
        self.assertTrue(any(e.get('scope') == 'tool_rounds' for e in events))
        self.assertIn('Inspected note.md.', str(model.calls[-3][0]))
        next_step = str(model.calls[-2][0])
        self.assertIn('original goal', next_step)
        self.assertIn('verified note.md', next_step)
        self.assertNotIn('raw tool evidence', next_step)

    async def test_failed_step_replans_using_completed_work(self):
        plan = {'steps': [{'id': 'a', 'title': 'First', 'goal': 'Do A', 'depends_on': []},
                          {'id': 'b', 'title': 'Second', 'goal': 'Do B', 'depends_on': ['a']}]}
        revised = {'steps': [{'id': 'c', 'title': 'Recover', 'goal': 'Finish B using A', 'depends_on': []}]}
        result, events, model = await self.run_plan([json.dumps(plan),
            '{"status":"completed","summary":"A saved to a.md"}',
            '{"status":"failed","summary":"B blocked"}', json.dumps(revised),
            '{"status":"completed","summary":"B done using a.md"}', 'Final'])
        self.assertEqual(result['final_answer'], 'Final')
        self.assertEqual(sum(e.get('type') == 'plan_created' for e in events), 2)
        self.assertIn('A saved to a.md', str(model.calls[3][0]))
        self.assertIn('B blocked', str(model.calls[3][0]))
        self.assertEqual([e['step_id'] for e in events if e.get('status') == 'running' and e.get('type') == 'plan_step'], ['a', 'b', 'c'])

    async def test_repeated_tool_batch_replans_instead_of_retrying_same_step(self):
        plan = {'steps': [{'id': 'a', 'title': 'Inspect', 'goal': 'Read the note', 'depends_on': []}]}
        revised = {'steps': [{'id': 'b', 'title': 'Recover', 'goal': 'Use the existing note', 'depends_on': []}]}

        class RepeatingPlanModel(PlanModel):
            async def complete(self, messages, tools):
                if tools and 1 <= len(self.calls) <= 4:
                    call_id = str(len(self.calls))
                    self.calls.append((messages, tools))
                    return {'role': 'assistant', 'tool_calls': [{'id': call_id, 'type': 'function',
                            'function': {'name': 'read_file', 'arguments': '{"path":"note.md"}'}}]}
                return await super().complete(messages, tools)

        events = []
        model = RepeatingPlanModel([json.dumps(plan), json.dumps(revised),
                                    '{"status":"completed","summary":"Note verified"}', 'Final'])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'note.md').write_text('a stable result')
            state = await run_agent('inspect', model, Config(data_dir=root, workdir=root, agent_mode='plan'),
                                    observe=events.append)
        self.assertEqual(state['final_answer'], 'Final')
        self.assertEqual([e['call_id'] for e in events if e.get('type') == 'tool_start'], ['1', '2', '3'])
        self.assertEqual([(e['step_id'], e['status']) for e in events if e.get('type') == 'plan_step'],
                         [('a', 'running'), ('a', 'failed'), ('b', 'running'), ('b', 'completed')])
        self.assertIn('多次返回相同结果', model.calls[5][0][-1]['content'])

    async def test_invalid_plan_is_retried_and_never_executed(self):
        result, events, model = await self.run_plan(['not json', '{"steps": []}'])
        self.assertEqual(result['status'], 'failed')
        self.assertIn('无法生成有效计划', result['stop_reason'])
        self.assertEqual(len(model.calls), 2)
        self.assertFalse(any(e.get('type') == 'plan_step' for e in events))

    async def test_unstructured_step_result_is_classified(self):
        plan = {'steps': [{'id': 'a', 'title': 'First', 'goal': 'Do A', 'depends_on': []}]}
        result, events, model = await self.run_plan([json.dumps(plan), 'Saved a.md',
            '{"status":"completed","summary":"Saved a.md"}', 'Final'])
        self.assertEqual(result['final_answer'], 'Final')
        self.assertIn('Saved a.md', str(model.calls[2][0]))
        self.assertTrue(any(e.get('status') == 'completed' for e in events if e.get('type') == 'plan_step'))

    async def test_replans_are_bounded(self):
        plan = {'steps': [{'id': 'a', 'title': 'First', 'goal': 'Do A', 'depends_on': []}]}
        failure = '{"status":"failed","summary":"blocked"}'
        result, events, model = await self.run_plan([json.dumps(plan), failure] * 3)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('重新规划次数已用尽', result['stop_reason'])
        self.assertEqual(sum(e.get('type') == 'plan_created' for e in events), 3)

    async def test_step_streams_progress_and_tools_to_chat(self):
        plan = {'steps': [{'id': 'a', 'title': 'Read', 'goal': 'Read note', 'depends_on': []}]}
        class StreamingModel:
            def __init__(self):
                self.answers = iter([
                    {'role': 'assistant', 'content': '先读取文件', 'tool_calls': [
                        {'id': 'read', 'type': 'function', 'function': {'name': 'read_file', 'arguments': '{"path":"note.md"}'}}]},
                    {'role': 'assistant', 'content': '已读取文件'},
                    {'role': 'assistant', 'content': '最终回复'},
                ])
                self.internal = iter([json.dumps(plan), '{"status":"completed","summary":"已验证文件内容"}'])
            async def complete(self, messages, tools):
                return {'role': 'assistant', 'content': next(self.internal)}
            async def stream(self, messages, tools, emit):
                response = next(self.answers)
                emit('thinking', '检查当前步骤')
                for character in response['content']:
                    emit('content', character)
                return response
        events = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'note.md').write_text('test')
            result = await run_agent('read', StreamingModel(),
                Config(data_dir=root, workdir=root, agent_mode='plan'), observe=events.append)
        self.assertEqual(result['final_answer'], '最终回复')
        content = ''.join(e['content'] for e in events if e.get('type') == 'model_delta' and e.get('kind') == 'content')
        self.assertEqual(content, '先读取文件最终回复')
        self.assertNotIn('status', content)
        kinds = [e.get('type') for e in events]
        self.assertLess(kinds.index('tool_start'), kinds.index('tool_result'))
        self.assertTrue(any(e.get('kind') == 'thinking' for e in events))

    async def test_react_validates_then_hands_off_with_prior_tools_and_streams_only_public_content(self):
        step = {'id': 'verify', 'title': 'Verify', 'goal': 'Verify remaining work', 'depends_on': []}

        def call(ident, name, arguments):
            return {'id': ident, 'type': 'function',
                    'function': {'name': name, 'arguments': json.dumps(arguments)}}

        def assistant(content, *calls):
            return {'role': 'assistant', 'content': content, **({'tool_calls': list(calls)} if calls else {})}

        class StreamingModel(PlanModel):
            async def stream(self, messages, tools, emit):
                self.calls.append((messages, tools))
                answer = next(self.answers)
                if answer['content']:
                    emit('content', answer['content'])
                return answer

        model = StreamingModel([
            assistant(None, call('read', 'read_file', {'path': 'note.md'})),
            assistant(None, call('invalid', 'create_plan', {'steps': [{**step, 'depends_on': ['missing']}]})),
            assistant('I will verify the result.', call('valid', 'create_plan', {'steps': [step]})),
            assistant('{"status":"completed","summary":"Confirmed the note"}'),
            assistant('Final answer'),
        ])
        events = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'note.md').write_text('Verified work already on disk.')
            result = await run_agent('Verify my work', model, Config(data_dir=root, workdir=root), observe=events.append)
        self.assertEqual(result['final_answer'], 'Final answer')
        self.assertEqual([event['source'] for event in events if event.get('type') == 'plan_created'], ['agent'])
        self.assertEqual([event['content'] for event in events if event.get('type') == 'model_delta'],
                         ['I will verify the result.', 'Final answer'])
        self.assertEqual([any(tool['function']['name'] == 'create_plan' for tool in tools)
                          for _, tools in model.calls], [True, True, True, False, False])
        invalid_reply = model.calls[2][0][-1]
        self.assertEqual(invalid_reply['tool_call_id'], 'invalid')
        self.assertIn('不存在的依赖', invalid_reply['content'])
        for messages, _ in model.calls[3:]:
            read_result = next(message for message in messages if message.get('tool_call_id') == 'read')
            self.assertIn('Verified work already on disk.', read_result['content'])
            self.assertTrue(any(message.get('tool_call_id') == 'valid' for message in messages))

class PlanResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_reuses_tool_round_and_step_summary(self):
        from kkbot.plugins.session import SessionStore

        plan = {'steps': [{'id': 'a', 'title': 'Prepare', 'goal': 'Prepare', 'depends_on': []},
                          {'id': 'b', 'title': 'Read', 'goal': 'Inspect note.md', 'depends_on': ['a']}]}
        call = {'id': 'read', 'type': 'function',
                'function': {'name': 'read_file', 'arguments': '{"path":"note.md"}'}}
        waiting = asyncio.Event()

        class InterruptedModel(PlanModel):
            async def complete(self, messages, tools):
                if len(self.calls) < 2:
                    return await super().complete(messages, tools)
                self.calls.append((messages, tools))
                if len(self.calls) == 3:
                    return {'role': 'assistant', 'tool_calls': [call]}
                waiting.set()
                await asyncio.Future()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'note.md').write_text('durable tool output')
            store = SessionStore(root)
            store.start('s', 'old', 'Original request', None, directory, 'plan')
            store.event('old', {'type': 'started'})
            task = asyncio.create_task(run_agent('Original request', InterruptedModel([
                json.dumps(plan), '{"status":"completed","summary":"first handoff"}']),
                Config(data_dir=root, workdir=root, agent_mode='plan'),
                observe=lambda event: store.event('old', event)))
            try:
                await asyncio.wait_for(waiting.wait(), 2)
                events = store.get('s')['runs'][0]['events']
                self.assertTrue(any(e.get('message') == 'first handoff' for e in events))
                self.assertTrue(any(e.get('type') == 'round_checkpoint' and e.get('step_id') == 'b' for e in events))
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                store.close()

            store = SessionStore(root)
            try:
                self.assertEqual(store.get('s')['runs'][0]['status'], 'interrupted')
                store.start('s', 'new', '继续', None, directory, 'plan')
                model = PlanModel(['{"status":"completed","summary":"read confirmed"}', 'Done'])
                result = await run_agent('继续', model, Config(data_dir=root, workdir=root, agent_mode='plan',
                    resume_plan=store.resumable_plan('s', 'new')), history=store.history_before('s', 'new'),
                    observe=lambda event: store.event('new', event))
                self.assertEqual(result['final_answer'], 'Done')
                self.assertEqual(len(model.calls), 2)
                messages = model.calls[0][0]
                self.assertIn('first handoff', messages[-3]['content'])
                self.assertEqual(messages[-2]['tool_calls'], [call])
                self.assertEqual(messages[-1]['tool_call_id'], 'read')
                self.assertIn('durable tool output', messages[-1]['content'])
                self.assertNotIn('durable tool output', str(model.calls[1][0]))
                new_events = store.get('s')['runs'][-1]['events']
                self.assertFalse(any(e.get('type') == 'tool_start' for e in new_events))
                self.assertTrue(any(e.get('message') == 'read confirmed' for e in new_events))
            finally:
                store.close()

    async def test_saved_step_report_resumes_at_classification(self):
        from kkbot.plugins.session import SessionStore

        steps = [{'id': 'a', 'title': 'Write', 'goal': 'Write a.md', 'depends_on': []}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = SessionStore(root)
            self.addCleanup(store.close)
            store.start('s', 'old', 'Task', None, directory, 'plan')
            for event in (
                {'type': 'plan_created', 'steps': steps},
                {'type': 'plan_step', 'status': 'running', 'step_id': 'a'},
                {'type': 'plan_step_report', 'step_id': 'a', 'answer': 'Saved a.md'},
                {'type': 'cancelled'},
            ):
                store.event('old', event)
            store.start('s', 'new', '继续', None, directory, 'plan')
            model = PlanModel(['{"status":"completed","summary":"Saved a.md"}', 'Final'])
            result = await run_agent('继续', model, Config(data_dir=root, workdir=root, agent_mode='plan',
                resume_plan=store.resumable_plan('s', 'new')))
            self.assertEqual(result['final_answer'], 'Final')
            self.assertIn('Saved a.md', str(model.calls[0][0]))
            self.assertFalse(model.calls[0][1])

    async def test_interrupted_final_response_only_regenerates_final_response(self):
        from kkbot.plugins.session import SessionStore

        steps = [{'id': 'a', 'title': 'Write', 'goal': 'Write a.md', 'depends_on': []}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = SessionStore(root)
            self.addCleanup(store.close)
            store.start('s', 'old', 'Task', None, directory, 'plan')
            store.event('old', {'type': 'plan_created', 'steps': steps})
            store.event('old', {'type': 'plan_step', 'step_id': 'a', 'status': 'completed', 'message': 'a.md saved'})
            store.event('old', {'type': 'plan_status', 'status': 'summarizing'})
            store.event('old', {'type': 'error'})
            store.start('s', 'new', '继续', None, directory, 'plan')
            model = PlanModel(['Final'])
            result = await run_agent('继续', model, Config(data_dir=root, workdir=root, agent_mode='plan',
                resume_plan=store.resumable_plan('s', 'new')))
            self.assertEqual(result['final_answer'], 'Final')
            self.assertIn('a.md saved', str(model.calls[0][0]))
            self.assertEqual(model.calls[0][1], [])

    def test_partial_tool_batch_observations_survive_another_interruption(self):
        from kkbot.plugins.session import SessionStore

        steps = [{'id': 'a', 'title': 'Write', 'goal': 'Write files', 'depends_on': []}]
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            self.addCleanup(store.close)
            store.start('s', 'old', 'Task', None, directory, 'plan')
            for event in (
                {'type': 'plan_created', 'steps': steps},
                {'type': 'plan_step', 'status': 'running', 'step_id': 'a'},
                {'type': 'tool_start', 'call_id': 'one', 'tool': 'write_file', 'arguments': '{"path":"one.md"}'},
                {'type': 'tool_result', 'call_id': 'one', 'content': {'path': 'one.md'}},
                {'type': 'tool_start', 'call_id': 'two', 'tool': 'write_file', 'arguments': '{"path":"two.md"}'},
                {'type': 'tool_result', 'call_id': 'two', 'content': {'cancelled': True}},
                {'type': 'cancelled'},
            ):
                store.event('old', event)
            store.start('s', 'new', '继续', None, directory, 'plan')
            resume = store.resumable_plan('s', 'new')
            observations = resume['progress']['observations']
            self.assertEqual([item['outcome'] for item in observations], ['returned', 'unconfirmed'])
            self.assertIn('one.md', observations[0]['result'])
            store.event('new', {'type': 'plan_created', **resume})
            store.event('new', {'type': 'cancelled'})
            store.start('s', 'again', '继续', None, directory, 'plan')
            self.assertEqual(store.resumable_plan('s', 'again')['progress']['observations'], observations)

    async def test_interrupted_plan_resumes_remaining_steps_after_restart(self):
        from kkbot.plugins.session import SessionStore
        plan = [{'id': 'a', 'title': 'First', 'goal': 'Do A', 'depends_on': []},
                {'id': 'b', 'title': 'Second', 'goal': 'Do B', 'depends_on': ['a']}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = SessionStore(root)
            store.start('s', 'old', 'Build the project', None, str(root), 'plan')
            store.event('old', {'type': 'plan_created', 'steps': plan, 'request': 'Build the project', 'completed': []})
            store.event('old', {'type': 'plan_step', 'step_id': 'a', 'status': 'completed', 'message': 'A saved'})
            store.event('old', {'type': 'plan_step', 'step_id': 'b', 'status': 'running'})
            store.event('old', {'type': 'cancelled'})
            store.close()
            store = SessionStore(root)
            self.assertEqual(store.get('s')['runs'][0]['agent_mode'], 'plan')
            store.start('s', 'new', '继续', None, str(root), 'plan')
            resume = store.resumable_plan('s', 'new')
            model = PlanModel(['{"status":"completed","summary":"B saved"}', 'Done'])
            events = []
            result = await run_agent('继续', model, Config(data_dir=root, workdir=root,
                agent_mode='plan', resume_plan=resume), observe=events.append,
                history=store.history_before('s', 'new'))
            self.assertEqual(result['status'], 'completed')
            self.assertEqual(len(model.calls), 2)
            self.assertIn('Build the project', str(model.calls[0][0]))
            self.assertIn('A saved', str(model.calls[0][0]))
            self.assertEqual([e['step_id'] for e in events if e.get('type') == 'plan_step' and e.get('status') == 'running'], ['b'])
            store.close()

    async def test_revised_plan_reused_ids_do_not_skip_new_steps(self):
        from kkbot.plugins.session import SessionStore
        first = [{'id': 'a', 'title': 'First', 'goal': 'A', 'depends_on': []}]
        revised = [{'id': 'a', 'title': 'New work', 'goal': 'B', 'depends_on': []}]
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            store.start('s', 'old', 'Task', None, directory, 'plan')
            store.event('old', {'type': 'plan_created', 'steps': first})
            store.event('old', {'type': 'plan_step', 'step_id': 'a', 'status': 'completed', 'message': 'A done'})
            store.event('old', {'type': 'plan_created', 'steps': revised})
            store.event('old', {'type': 'error'})
            store.start('s', 'new', '继续', None, directory, 'plan')
            resume = store.resumable_plan('s', 'new')
            self.assertEqual(resume['completed'][0]['id'], None)
            self.assertEqual(resume['steps'][0]['title'], 'New work')
            store.close()

    async def test_processor_passes_resume_and_preserves_it_after_early_cancel(self):
        from kkbot.plugins.inbox.main import Inbox
        from kkbot.plugins.outbox.main import Outbox
        from kkbot.plugins.message_processor.main import MessageProcessor
        from kkbot.plugins.session import SessionStore
        plan = [{'id': 'a', 'title': 'One', 'goal': 'Do it', 'depends_on': []}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store, inbox = SessionStore(root), Inbox()
            store.start('s', 'old', 'Original', None, directory)
            store.event('old', {'type': 'plan_created', 'steps': plan, 'source': 'agent'})
            store.event('old', {'type': 'error'})
            store.start('s', 'early', '继续', None, directory)
            store.event('early', {'type': 'cancelled'})
            seen, finished = {}, asyncio.Event()
            async def execute(prompt, history, model, workdir, emit, run_id, **options):
                seen.update(options)
                emit({'type': 'response', 'content': 'done'})
                finished.set()
            outbox = Outbox()
            processor = MessageProcessor(inbox, outbox, execute, store)
            processor.submit(run_id='wrong-dir', session_id='s', prompt='继续', history=[], model=None,
                             workdir=root / 'elsewhere')
            await asyncio.wait_for(outbox.receive(), 2)
            error = await asyncio.wait_for(outbox.receive(), 2)
            self.assertEqual(error['type'], 'error')
            self.assertIn('原工作目录', error['message'])
            self.assertFalse(seen)
            processor.submit(run_id='new', session_id='s', prompt='继续', history=[], model=None,
                             workdir=root)
            await asyncio.wait_for(finished.wait(), 2)
            self.assertEqual(seen['resume_plan']['request'], 'Original')
            self.assertEqual(seen['resume_plan']['steps'], plan)
            self.assertEqual(seen['resume_plan']['source'], 'agent')
            self.assertNotIn('agent_mode', seen)
            await inbox.close()
            store.close()

    def test_legacy_mode_migration_infers_plan_events(self):
        import sqlite3
        from kkbot.plugins.session import SessionStore
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / 'sessions'
            folder.mkdir()
            db = sqlite3.connect(folder / 'conversations.sqlite3')
            db.executescript('''
                CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE runs (id TEXT PRIMARY KEY, session_id TEXT, prompt TEXT NOT NULL,
                    model_id TEXT, workdir TEXT, status TEXT NOT NULL, started TEXT NOT NULL, ended TEXT);
                CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL, data TEXT NOT NULL);
                INSERT INTO sessions VALUES ('s', 'task', 'now');
                INSERT INTO runs VALUES ('old', 's', 'task', NULL, '', 'failed', 'now', 'now');
                INSERT INTO events (run_id,timestamp,data) VALUES ('old','now','{"type":"plan_status","status":"planning"}');
            ''')
            db.commit()
            db.close()
            store = SessionStore(directory)
            self.assertEqual(store.get('s')['runs'][0]['agent_mode'], 'plan')
            store.close()
