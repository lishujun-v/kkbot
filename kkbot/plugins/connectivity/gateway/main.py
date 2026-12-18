"""Small allowlist for mobile. All resource IDs and run options are server-owned."""
import asyncio
import hashlib
import json
import re
import uuid

from ...base import BuiltinPlugin
from ...messaging.run_access import RUN_ACCESS
from ...observability.logging import get_logger
from ..catalog import CATALOG
from ..devices import DEVICES
from ..push import PUSH
from .files import Transfers
from .history import history, step
from .options import FIELDS, RunOptions

GATEWAY = 'mobile.gateway'
log = get_logger(__name__)
MODE_PERMISSIONS = {'ask': 'approval', 'auto': 'auto_run'}


class MobilePeer:
    def __init__(self, devices, access, key, send, artifacts, catalog, push):
        self.push = push
        self.catalog = catalog
        self.options = RunOptions(access)
        self.files = Transfers(devices, key, access, artifacts)
        self.devices, self.access, self.key, self.send = devices, access, key, send
        self.connection = access.connect(self.publish)
        self.replay = None
        self.last_seq = 0
        self.waiting = set()

    def publish(self, event):
        # Project only fixed labels. Thinking, node payloads and provider errors stay local.
        kind = event.get('type')
        label = None
        if event.get('node') == 'llm' and event.get('status') == 'running' and not kind:
            label = '正在等待模型响应…'
        elif kind == 'plan_status':
            label = {'planning': '正在制定计划…', 'resuming': '正在恢复计划…',
                     'replanning': '正在根据已有成果重新规划…', 'summarizing': '正在汇总结果…'
                     }.get(event.get('status'), '正在处理任务…')
        elif kind == 'model_retry':
            label = '模型请求失败，正在重试…'
        elif kind == 'tool_loop_detected':
            label = '检测到工具重复执行，正在处理已有结果…'
        elif kind in ('model_delta', 'model_usage'):
            if event.get('kind') != 'content' and event['run_id'] in self.waiting:
                label = '正在处理任务…'
            self.waiting.discard(event['run_id'])
        if label:
            if kind == 'model_retry' or not kind:
                self.waiting.add(event['run_id'])
            kind = 'progress'
        elif kind in ('response', 'error', 'cancelled', 'interrupted'):
            self.waiting.discard(event['run_id'])
        if not kind:
            return
        data = dict(type=kind, run=event['run_id'], seq=event.get('event_seq', 0))
        if label:
            data['label'] = label
        elif kind == 'model_delta' and event.get('kind') == 'content':
            data['text'] = event['content']
        elif kind in ('tool_start', 'tool_result'):
            content = event.get('content')
            data.update(step(kind, event.get('tool'), isinstance(content, dict) and content.get('error')))
        elif kind == 'response':
            data['text'] = event['content']
        elif kind == 'error':
            data['text'] = '任务失败，请在电脑上查看详情'
        elif kind in ('user_question', 'approval_request', 'user_question_resolved',
                      'approval_resolved', 'approval_error', 'user_answer_error'):
            data['request_id'] = event['request_id']
            if kind == 'user_question':
                for field in ('question', 'question_type', 'options', 'placeholder', 'input_hint'):
                    if field in event:
                        data[field] = event[field]
            elif kind == 'approval_request' and self.devices.grant(self.key)['approval']:
                for field in ('command', 'workdir', 'justification'):
                    data[field] = event.get(field)
        elif kind not in ('attached', 'queued', 'started', 'cancelled', 'interrupted'):
            return
        if self.replay is None:
            self.send(data)
        elif kind == 'model_delta':
            self.replay.append(data['text'])
            self.last_seq = data['seq']
        elif kind in ('response', 'error', 'cancelled', 'interrupted'):
            self.replay.clear()
            self.send(data)
        else:
            self._flush(event['run_id'])
            self.send(data)
        if kind in ('response', 'error', 'cancelled', 'interrupted'):
            log.info('Mobile terminal event queued run={} type={} replay={}',
                     data['run'], kind, self.replay is not None)

    def _flush(self, run):
        if self.replay:
            self.send(dict(type='model_delta', run=run, text=''.join(self.replay), seq=self.last_seq))
            self.replay.clear()

    async def command(self, msg):
        grant = self.devices.grant(self.key)
        if not grant:
            raise PermissionError
        kind = msg['type']
        if kind == 'catalog':
            if msg.get('op') in ('run_options', 'workspaces'):
                rid, op = msg.get('id'), msg['op']
                if not isinstance(rid, str) or not re.fullmatch('[0-9a-f]{32}', rid):
                    raise ValueError
                try:
                    if op == 'workspaces':
                        result = await asyncio.to_thread(self.options.catalog, op, msg, grant)
                    else:
                        result = self.options.catalog(op, msg, grant)
                    current = self.devices.grant(self.key)
                    if not current or not current[op]:
                        raise ValueError
                except (OSError, ValueError, TypeError, KeyError):
                    result = dict(error=True)
                self.send(dict(type='catalog', id=rid, **result))
            else:
                self.send(await self.catalog.request(self.key, msg))
            return
        if kind == 'file':
            self.send(await self.files.request(msg))
            return
        if kind in ('threads', 'history'):
            try:
                result = await history(self.devices, self.access.sessions, self.key, msg)
                if self.devices.grant(self.key):
                    self.send(result)
            except (ValueError, KeyError, TypeError):
                self.send(dict(type='history_error'))
            return
        mid = msg['message']
        if not isinstance(mid, str) or not re.fullmatch('[a-f0-9]{32}', mid):
            raise ValueError
        record = self.devices.submission(self.key, mid)
        session = record['session'] if record else grant['session']
        if kind in ('approval_decision', 'user_answer'):
            rid = msg.get('request_id')
            approval = kind == 'approval_decision'
            field = 'approved' if approval else 'answer'
            value = msg.get(field)
            if (not record or record['run'] not in self.connection.subscriptions
                    or set(msg) != {'type', 'message', 'request_id', field}
                    or not isinstance(rid, str) or not re.fullmatch('[0-9a-f]{32}', rid)
                    or (approval and (not grant['approval'] or type(value) is not bool))):
                self.send(dict(type='approval_error' if approval else 'user_answer_error',
                               message=mid, request_id=rid if isinstance(rid, str) else None))
                return
            await self.connection.dispatch(dict(type=kind, run_id=record['run'], request_id=rid,
                                                **{field: value}))
            return
        if kind == 'run' and set(msg) - {'execution_mode', 'thread', 'attachment', 'push_token', *FIELDS} == {'type', 'message', 'prompt'}:
            mode = msg.get('execution_mode', 'safe')
            permission = MODE_PERMISSIONS.get(mode)
            if mode != 'safe' and (not permission or not grant[permission]):
                self.send(dict(type='failed', message=mid, text='当前设备无权使用所选执行模式'))
                return
            prompt = msg['prompt']
            if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 8000 or len(prompt) > 8000:
                raise ValueError
            body = prompt.encode()
            if 'thread' in msg:
                anchor = msg['thread']
                if anchor == 'new':
                    session = None
                else:
                    previous = self.devices.submission(self.key, anchor) if isinstance(anchor, str) else None
                    if not previous:
                        raise ValueError
                    session = previous['session']
                    self.access.sessions.metadata(session)
                body = b'\xfethread:' + anchor.encode() + b':' + body
            if 'attachment' in msg:
                attachment = msg['attachment']
                if not isinstance(attachment, str) or not re.fullmatch('[a-f0-9]{64}', attachment):
                    raise ValueError
                body = b'\xfdfile:' + attachment.encode() + b':' + body
            selected = {field: msg[field] for field in FIELDS if field in msg}
            if selected:
                try:
                    encoded = json.dumps(selected, sort_keys=True).encode()
                    if len(encoded) > 8192:
                        raise ValueError
                    options = self.options.prepare(msg, grant)
                except (OSError, ValueError, KeyError, TypeError):
                    self.send(dict(type='failed', message=mid, text='任务选项已失效，请检查电脑设置后重新选择'))
                    return
                body = b'\xfcoptions:' + len(encoded).to_bytes(4, 'big') + encoded + body
            else:
                options = {}
            if permission:
                body = b'\xff' + mode.encode() + b':' + body
            digest = hashlib.sha256(body).hexdigest()
            if record:
                session = record['session']
                if record['digest'] != digest:
                    raise ValueError
            else:
                if session and session in self.access.processor.session_ids.values():
                    raise ValueError('已有任务正在执行')
                if 'attachment' in msg:
                    path = await self.files.consume(attachment)
                    if (not self.files.allowed() or self.devices.submission(self.key, mid)
                            or session and session in self.access.processor.session_ids.values()):
                        path.unlink(missing_ok=True)
                        raise ValueError
                    current = self.devices.grant(self.key)
                    if (not current or (permission and not current[permission])
                            or (('model_id' in msg or 'task_mode' in msg) and not current['run_options'])
                            or ('workspace' in msg and not current['workspaces'])):
                        path.unlink(missing_ok=True)
                        raise ValueError
                    prompt += f'\n\n附件文件路径：\n- {path}'
                run = uuid.uuid4().hex
                session = session or uuid.uuid4().hex
                self.devices.reserve(self.key, session, mid, digest, run)
                self.push.watch(run, self.key, msg.get('push_token'))
                # Reserve first. A crash between reservation and submit never replays a tool.
                try:
                    await self.connection.dispatch(dict(type='run', run_id=run, session_id=session,
                                                        prompt=prompt, execution_mode=mode, **options))
                except (ValueError, TypeError, KeyError):
                    self.push.discard(run)
                    self.send(dict(type='failed', message=mid, text='提交失败，请检查电脑端模型和任务配置'))
                    return
                except BaseException:
                    self.push.discard(run)
                    raise
                self.send(dict(type='accepted', message=mid, run=run))
                return
        elif kind == 'cancel' and set(msg) == {'type', 'message'} and record and grant['stop']:
            run = record['run']
            if run not in self.connection.subscriptions:
                raise ValueError
            await self.connection.dispatch(dict(type='cancel', run_id=run))
            return
        elif kind != 'resume' or set(msg) - {'type', 'message', 'after'}:
            raise ValueError
        if not record:
            self.send(dict(type='unknown', message=mid))
            return
        run = record['run']
        self.send(dict(type='accepted', message=mid, run=run))
        self.replay = []
        self.waiting.add(run)  # The cursor may be just after a model wait event.
        try:
            await self.connection.dispatch(dict(type='resume', session_id=session, run_id=run,
                                                after=msg.get('after', 0)))
            self._flush(run)
        except KeyError:
            self.send(dict(type='interrupted', run=run))
        finally:
            if run not in self.connection.subscriptions:
                self.waiting.discard(run)
            self.replay = None


class GatewayPlugin(BuiltinPlugin):
    name = 'mobile-gateway'
    requires = (PUSH, CATALOG, DEVICES, RUN_ACCESS, 'workspace.artifacts')
    provides = (GATEWAY,)

    def setup(self, ctx):
        devices, access = ctx.get(DEVICES), ctx.get(RUN_ACCESS)
        artifacts = ctx.get('workspace.artifacts')
        catalog = ctx.get(CATALOG)
        push = ctx.get(PUSH)
        ctx.provide(GATEWAY, lambda key, send: MobilePeer(devices, access, key, send, artifacts, catalog, push))


Plugin = GatewayPlugin
