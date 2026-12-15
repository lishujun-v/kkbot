"""Consume admitted messages and publish their task events."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from ...observability.logging import get_logger
from ...base import BuiltinPlugin
from ...agent.environment import RunControls, RunOptions
from ...agent.task_modes import DEFAULT_TASK_MODE, validate_task_mode
from ...sessions.session import is_plan_continuation, with_file_references

log = get_logger(__name__)
TERMINAL_EVENTS = ('response', 'error', 'cancelled', 'interrupted')


def visible_event(event, run_id, session_id=None):
    if event.get('type') in ('round_checkpoint', 'plan_step_report'):
        return None
    envelope = {**event, 'run_id': run_id}
    if event.get('type') == 'plan_created':
        envelope.pop('progress', None)
    if session_id:
        envelope['session_id'] = session_id
    return envelope


async def execute_agent(agent_run, paths, inspection, prompt, history, model, workdir, emit, run_id=None, *, scheduler=None, execution_mode='safe', approval=None, agent_mode='react', ask_user=None, resume_plan=None, controls=None, task_mode=DEFAULT_TASK_MODE, resume_workflow=None, apps_directory=None, browser_preview=None, evolution=None, checkpoint=None):
    from ...agent.service import Config
    config = Config(data_dir=paths.data, workdir=workdir, trace_dir=paths.workspace,
                    web_shell=True, run_id=run_id, inspection=inspection, scheduler=scheduler,
                    execution_mode=execution_mode, approval=approval, agent_mode=agent_mode, ask_user=ask_user, resume_plan=resume_plan,
                    controls=controls, task_mode=task_mode, resume_workflow=resume_workflow,
                    apps_directory=apps_directory, browser_preview=browser_preview, evolution=evolution,
                    execution_checkpoint=checkpoint)
    phase = {'name': '准备任务'}
    active_tools = {}

    def tool_phase():
        return '工具执行：' + '、'.join(dict.fromkeys(active_tools.values()))

    def observe(event):
        if event.get('type') == 'tool_start':
            active_tools[event.get('call_id')] = event.get('tool', '未知工具')
            phase['name'] = tool_phase()
        elif event.get('type') == 'tool_result':
            active_tools.pop(event.get('call_id'), None)
            content = event.get('content')
            if active_tools and not (isinstance(content, dict) and content.get('cancelled')):
                phase['name'] = tool_phase()
        elif event.get('node') == 'llm' and event.get('status') == 'running':
            phase['name'] = '模型请求'
        elif event.get('node') and event.get('parent') != 'loop' and event.get('status') == 'running':
            phase['name'] = '执行阶段：' + event['node']
        emit(event)
    try:
        result = await agent_run(prompt, model, config, observe=observe, history=history)
        if result['status'] == 'completed':
            emit({'type': 'response', 'content': result['final_answer']})
        elif result.get('stop_reason') in ('iteration_limit', 'repeated_tool_batch') and result.get('final_answer'):
            emit({'type': 'response', 'content': result['final_answer'], 'stop_reason': result['stop_reason']})
        else:
            reason = result.get('stop_reason', '任务未完成')
            if reason == 'timeout':
                seconds = config.timeout_seconds
                hours, remainder = divmod(seconds, 3600)
                budget = f'{hours:g} 小时' if hours and not remainder else f'{seconds:g} 秒'
                reason = f'任务整体执行超时（{budget}），当前阶段：{phase["name"]}'
            emit({'type': 'error', 'message': reason})
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception('Agent execution failed')
        emit({'type': 'error', 'message': '任务执行失败，请查看服务端日志'})


@dataclass(frozen=True)
class IncomingMessage:
    run_id: str
    session_id: str | None
    prompt: str
    history: list
    controls: RunControls
    workdir: object
    agent_mode: str = 'react'
    file_references: tuple[dict, ...] = ()
    task_mode: str = DEFAULT_TASK_MODE


class MessageProcessor:
    def __init__(self, inbox, outbox, execute, sessions, approval=None, questions=None):
        self.inbox, self.outbox = inbox, outbox
        self.execute, self.sessions = execute, sessions
        self.approval = approval
        self.questions = questions
        self.persisted = set()
        self.session_ids = {}
        self.running = set()
        self.cancel_requested = set()
        self.controls = {}

    def emit(self, run_id, event):
        if run_id in self.persisted:
            stamp, seq = self.sessions.append_event(run_id, event)
            event = {**event, 'event_seq': seq}
        else:
            stamp = datetime.now(timezone.utc).isoformat()
        envelope = visible_event({**event, 'timestamp': stamp}, run_id, self.session_ids.get(run_id))
        if envelope is not None:
            self.outbox.publish(envelope)
        if event.get('type') in TERMINAL_EVENTS:
            self.persisted.discard(run_id)
            self.session_ids.pop(run_id, None)
            self.cancel_requested.discard(run_id)
            self.controls.pop(run_id, None)

    def update_settings(self, run_id, changes, load_model, request_id):
        controls = self.controls.get(run_id)
        if controls is None or run_id in self.cancel_requested:
            raise ValueError('任务已结束或正在停止')
        previous = controls.options
        model_id = changes.get('model_id', previous.model_id)
        effort = changes.get('reasoning_effort', previous.reasoning_effort if model_id == previous.model_id else None)
        mode = changes.get('execution_mode', previous.execution_mode)
        if model_id is not None and (not isinstance(model_id, str) or not model_id):
            raise ValueError('模型标识无效')
        if mode not in ('safe', 'ask', 'auto'):
            raise ValueError('执行模式无效')
        task_mode = validate_task_mode(changes.get('task_mode', previous.task_mode))
        model = previous.model
        if (model_id, effort) != (previous.model_id, previous.reasoning_effort):
            model, model_id, effort = load_model(model_id, effort)
        current = RunOptions(model, model_id, effort, mode, task_mode)
        controls.options = current
        if self.approval and previous.execution_mode == 'ask' and mode != 'ask':
            self.approval.resolve_pending(run_id, automatic=mode == 'auto')
        self.emit(run_id, {'type': 'run_settings_changed', **current.public(), 'request_id': request_id})

    def submit(self, *, run_id, session_id, prompt, history, model, workdir, model_id=None,
               execution_mode='safe', agent_mode='react', reasoning_effort=None, connection_lane=None,
               on_admitted=None, file_references=(), background='', page_resource=None, capture_changes=False, live_settings=False, task_mode=DEFAULT_TASK_MODE, browser_preview=None):
        validate_task_mode(task_mode)
        if run_id in self.inbox.ids:
            raise ValueError('任务 ID 重复')
        if session_id:
            self.sessions.start(session_id, run_id, prompt, model_id, str(workdir), agent_mode,
                                task_mode=task_mode, **({'file_references': file_references} if file_references else {}))
            self.persisted.add(run_id)
            self.session_ids[run_id] = session_id

        controls = RunControls(RunOptions(model, model_id, reasoning_effort, execution_mode, task_mode))
        message = IncomingMessage(run_id, session_id, prompt, history, controls, workdir,
                                  agent_mode, tuple(file_references), task_mode)

        origin = {'page_resource': page_resource} if page_resource else {}

        async def consume(item):
            self.running.add(item.run_id)
            try:
                selected = item.controls.options
                history = item.history
                if item.run_id in self.persisted:
                    self.emit(item.run_id, {'type': 'started', **selected.public(), **origin})
                    history = self.sessions.history_before(item.session_id, item.run_id)
                emit = lambda event: self.emit(item.run_id, event)
                options = {}
                if capture_changes:
                    options["capture_changes"] = True
                if browser_preview is not None:
                    options['browser_preview'] = browser_preview
                if live_settings:
                    options['controls'] = item.controls
                if live_settings or selected.execution_mode != 'safe':
                    options['execution_mode'] = selected.execution_mode
                    if self.approval:
                        options['approval'] = lambda command, cwd, reason: self.approval.request(item.run_id, emit, command, cwd, reason)
                if self.questions:
                    options['ask_user'] = lambda question: self.questions.request(item.run_id, emit, question)
                if item.agent_mode != 'react':
                    options['agent_mode'] = item.agent_mode
                if selected.task_mode != DEFAULT_TASK_MODE:
                    options['task_mode'] = selected.task_mode
                if item.session_id and not item.file_references and is_plan_continuation(item.prompt):
                    resume = self.sessions.resumable_plan(item.session_id, item.run_id)
                    if resume:
                        if resume.get('workdir') and resume['workdir'] != str(item.workdir):
                            emit({'type': 'error', 'message': f"请切换回原工作目录再继续：{resume['workdir']}"})
                            return
                        options['resume_plan'] = resume
                    if selected.task_mode == 'code':
                        restore_workflow = getattr(self.sessions, 'resumable_code_workflow', None)
                        workflow = (restore_workflow(item.session_id, item.run_id, str(item.workdir))
                                    if restore_workflow else None)
                        if workflow:
                            options['resume_workflow'] = workflow
                prompt = with_file_references(item.prompt, item.file_references)
                if background:
                    prompt += '\n\n' + background
                await self.execute(prompt, history, selected.model, item.workdir, emit, item.run_id, **options)
            except asyncio.CancelledError:
                self.emit(item.run_id, {'type': 'cancelled'})
                raise
            except Exception:
                log.exception('Message processing failed run_id={}', item.run_id)
                self.emit(item.run_id, {'type': 'error', 'message': '消息处理失败，请查看服务端日志'})
            finally:
                self.running.discard(item.run_id)
                self.controls.pop(item.run_id, None)

        try:
            ahead = self.inbox.submit_message(run_id, message, consume, session_id or connection_lane,
                                              admission_scope=connection_lane)
        except Exception:
            if run_id in self.persisted:
                self.sessions.event(run_id, {'type': 'error', 'message': '任务未能进入队列'})
                self.persisted.discard(run_id)
                self.session_ids.pop(run_id, None)
            raise
        if on_admitted is not None:
            on_admitted()
        if live_settings:
            self.controls[run_id] = controls
        if ahead:
            self.emit(run_id, {'type': 'queued', 'ahead': ahead, **controls.options.public(), **origin})
        return ahead

    def cancel(self, run_id):
        if run_id in self.cancel_requested or not self.inbox.cancel(run_id):
            return False
        if run_id in self.running:
            self.cancel_requested.add(run_id)
        else:
            self.emit(run_id, {'type': 'cancelled'})
        return True

    async def close(self):
        for run_id in list(self.inbox.ids):
            self.cancel(run_id)
        await self.inbox.wait()


class MessageProcessorPlugin(BuiltinPlugin):
    name = 'message-processor'
    inject = ('message.inbox', 'message.outbox', 'approval.broker', 'question.broker')
    provides = ('message.processor',)

    def __init__(self, config, *, execute, sessions, approval=None, questions=None):
        super().__init__(config)
        self.execute, self.sessions = execute, sessions
        self.approval = approval
        self.questions = questions

    def setup(self, ctx):
        processor = MessageProcessor(ctx.get('message.inbox'), ctx.get('message.outbox'), self.execute, self.sessions,
                                     self.approval or ctx.get('approval.broker'), self.questions or ctx.get('question.broker'))
        ctx.provide('message.processor', processor)
        ctx.effect(processor.close)


Plugin = MessageProcessorPlugin
