"""Transport-independent command dispatch and per-client subscriptions."""
from functools import partial

from ...agent.task_modes import DEFAULT_TASK_MODE
from ...observability.logging import get_logger
from ..message_processor import TERMINAL_EVENTS, visible_event

log = get_logger(__name__)


class RunConnection:
    def __init__(self, service, publish, context, preview):
        self.service = service
        self.publish = publish
        self.context = context
        self.preview = preview
        self.lane = object()
        self.subscriptions = {}
        self.closed = False

    def _subscribe(self, run_id, session_id):
        self.subscriptions[run_id] = session_id
        self.service.bus.subscribe(run_id, self._receive)
        if self.preview:
            self.preview.attach(run_id, self.lane, self.publish)

    def _unsubscribe(self, run_id):
        self.subscriptions.pop(run_id, None)
        self.service.bus.unsubscribe(run_id, self._receive)
        if self.preview:
            self.preview.detach(run_id, self.lane)

    def _receive(self, event):
        if event.get('type') in TERMINAL_EVENTS:
            self._unsubscribe(event['run_id'])
        try:
            self.publish(event)
        except Exception:
            # A failed adapter must not interrupt delivery to other subscribers.
            log.exception('Client event delivery failed run_id={}', event['run_id'])
            self.close()

    def close(self):
        self.closed = True
        self.service.connections.discard(self)
        for run_id, session_id in tuple(self.subscriptions.items()):
            self._unsubscribe(run_id)
            if session_id is None:
                self.service.processor.cancel(run_id)

    async def dispatch(self, data):
        if self.closed:
            raise ValueError('连接已关闭')
        if not isinstance(data, dict):
            raise ValueError('不支持的消息类型')
        run_id = data.get('run_id')
        if (not isinstance(run_id, str) or not 1 <= len(run_id) <= 128
                or not all(c.isascii() and (c.isalnum() or c in '-_') for c in run_id)):
            raise ValueError('任务 ID 无效')
        kind = data.get('type')
        if kind == 'update_run_settings':
            return self._update(run_id, data)
        if kind in ('cancel', 'user_answer', 'approval_decision', 'app_preview_result'):
            if run_id in self.subscriptions:
                self._control(run_id, data)
            return
        if kind not in ('run', 'resume'):
            raise ValueError('不支持的消息类型')
        session_id = data.get('session_id')
        if session_id is not None and (not isinstance(session_id, str) or not 1 <= len(session_id) <= 128):
            raise ValueError('会话 ID 无效')
        if kind == 'resume':
            return self._resume(run_id, session_id, data.get('after', 0))
        await self._submit(run_id, session_id, data)

    async def _submit(self, run_id, session_id, data):
        run = self.service.prepare(data)
        context = await self.context.resolve(data, session_id, run.workdir)
        if self.closed:
            raise ValueError('连接已关闭')
        self.service.processor.submit(
            **context, run_id=run_id, session_id=session_id, prompt=run.prompt, history=run.history,
            model=run.model, model_id=run.model_id, file_references=run.references,
            execution_mode=data.get('execution_mode', 'safe'), agent_mode=data.get('agent_mode', 'react'),
            reasoning_effort=run.effort, connection_lane=self.lane,
            task_mode=data.get('task_mode', DEFAULT_TASK_MODE), live_settings=True,
            on_admitted=lambda: self._subscribe(run_id, session_id),
            browser_preview=partial(self.preview.request, run_id) if self.preview else None)
        log.info('Task accepted run_id={} history_messages={}', run_id, len(run.history))

    def _resume(self, run_id, session_id, cursor):
        if not session_id or type(cursor) is not int or not 0 <= cursor < 2**63:
            raise ValueError('恢复参数无效')
        sessions = self.service.sessions
        status = sessions.run_status(session_id, run_id)
        # Do not yield between replay and subscription. Adapters enqueue synchronously.
        for event in sessions.events_after(run_id, cursor):
            envelope = visible_event(event, run_id, session_id)
            if envelope is not None:
                self.publish(envelope)
        if self.service.processor.session_ids.get(run_id) == session_id:
            self._subscribe(run_id, session_id)
            self.publish({'type': 'attached', 'run_id': run_id, 'status': status})
        elif status in ('queued', 'running', 'interrupted'):
            self.publish({'type': 'interrupted', 'run_id': run_id})

    def _update(self, run_id, data):
        request_id = data.get('request_id')
        try:
            if run_id not in self.subscriptions:
                raise ValueError('当前连接未订阅此任务')
            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
                raise ValueError('设置请求 ID 无效')
            changes = data.get('settings')
            if not isinstance(changes, dict) or not changes or changes.keys() - {
                    'model_id', 'reasoning_effort', 'execution_mode', 'task_mode'}:
                raise ValueError('任务设置无效')
            self.service.processor.update_settings(run_id, changes, self.service.load_model, request_id)
        except (ValueError, TypeError, KeyError) as exc:
            self.publish({'type': 'run_settings_error', 'run_id': run_id,
                          'request_id': request_id, 'message': str(exc)})

    def _control(self, run_id, data):
        kind = data['type']
        request_id = data.get('request_id')
        if kind == 'app_preview_result':
            if self.preview:
                self.preview.resolve(self.lane, run_id, request_id, data.get('result'))
        elif kind == 'cancel':
            self.service.processor.cancel(run_id)
        elif kind == 'user_answer':
            if not self.service.questions.answer(run_id, request_id, data.get('answer')):
                self.publish({'type': 'user_answer_error', 'run_id': run_id,
                              'request_id': request_id, 'message': '回答无效或问题已失效'})
        elif not isinstance(request_id, str) or not self.service.approval.decide(
                run_id, request_id, data.get('approved')):
            self.publish({'type': 'approval_error', 'run_id': run_id,
                          'request_id': request_id, 'message': '授权请求无效或已失效'})
