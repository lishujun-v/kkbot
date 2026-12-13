"""Persistent, server-owned scheduled agent tasks."""
import asyncio
import math
import os
import time
import uuid
from pathlib import Path

from ..observability.logging import get_logger
from ..base import BuiltinPlugin
from ..messaging.inbox import Inbox
from ..messaging.outbox import Outbox
from ..messaging.message_processor import MessageProcessor

log = get_logger(__name__)


class Scheduler:
    def __init__(self, sessions, execute, model_factory, settings, workspace, lanes):
        self.sessions, self.db = sessions, sessions.db
        self.execute, self.model_factory, self.settings = execute, model_factory, settings
        self.workspace = workspace
        self.inbox, self.outbox = Inbox(lanes=lanes), Outbox()
        self.processor = MessageProcessor(self.inbox, self.outbox, execute, sessions)
        self.wakeup = asyncio.Event()
        self.runner = self.sender = None
        self.active = {}
        self.db.execute('''CREATE TABLE IF NOT EXISTS schedules (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL, prompt TEXT NOT NULL,
            model_id TEXT, next_at REAL NOT NULL, interval_seconds REAL,
            enabled INTEGER NOT NULL DEFAULT 1, last_error TEXT)''')
        self.db.commit()

    def list(self):
        columns = ('id', 'session_id', 'prompt', 'model_id', 'next_at', 'interval_seconds', 'enabled', 'last_error')
        return [dict(zip(columns, row)) for row in self.db.execute(
            'SELECT id,session_id,prompt,model_id,next_at,interval_seconds,enabled,last_error FROM schedules ORDER BY next_at')]

    def create(self, payload):
        if not isinstance(payload, dict) or set(payload) - {'prompt', 'next_at', 'interval_seconds', 'model_id'}:
            raise ValueError('定时任务格式无效')
        prompt, when = payload.get('prompt'), payload.get('next_at')
        interval, model_id = payload.get('interval_seconds'), payload.get('model_id')
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8192:
            raise ValueError('任务内容无效')
        if isinstance(when, bool) or not isinstance(when, (int, float)) or not math.isfinite(when) or when < 0:
            raise ValueError('执行时间无效')
        if interval is not None and (isinstance(interval, bool) or not isinstance(interval, (int, float))
                                     or not math.isfinite(interval) or interval < 60):
            raise ValueError('重复间隔至少为 60 秒')
        if model_id is not None and (not isinstance(model_id, str) or not model_id):
            raise ValueError('模型标识无效')
        # Validate the profile before accepting a task.
        self.settings.select(model_id) if model_id is not None else self.settings.load()
        job_id = uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO schedules VALUES (?,?,?,?,?,?,1,NULL)',
                            (job_id, 'schedule-' + job_id, prompt, model_id, float(when), interval))
        self.wakeup.set()
        return next(row for row in self.list() if row['id'] == job_id)

    def delete(self, job_id):
        with self.db:
            if not self.db.execute('DELETE FROM schedules WHERE id=?', (job_id,)).rowcount:
                raise KeyError('定时任务不存在')
        self.wakeup.set()

    async def start(self):
        if os.environ.get('KKBOT_EVOLUTION_PREVIEW_ROOT'):
            return
        self.runner = asyncio.create_task(self._run(), name='kkbot-scheduler')
        self.sender = asyncio.create_task(self._drain(), name='kkbot-scheduler-outbox')

    async def close(self):
        for task in (self.runner, self.sender):
            if task:
                task.cancel()
        await asyncio.gather(*(t for t in (self.runner, self.sender) if t), return_exceptions=True)
        await self.processor.close()
        await self.inbox.close()

    async def _drain(self):
        while True:
            event = await self.outbox.receive()
            if event.get('type') in ('response', 'error', 'cancelled'):
                self.active.pop(event.get('run_id'), None)

    async def _run(self):
        while True:
            self.wakeup.clear()
            now = time.time()
            due = [job for job in self.list() if job['enabled'] and job['next_at'] <= now]
            for job in due:
                await self._dispatch(job, now)
            pending = [job['next_at'] for job in self.list() if job['enabled']]
            delay = max(0.05, min(60, min(pending) - time.time())) if pending else 60
            try:
                await asyncio.wait_for(self.wakeup.wait(), delay)
            except asyncio.TimeoutError:
                pass

    async def _dispatch(self, job, now):
        interval = job['interval_seconds']
        # Skip missed intervals and never replay an already dispatched occurrence.
        next_at = job['next_at'] + (math.floor((now - job['next_at']) / interval) + 1) * interval if interval else job['next_at']
        with self.db:
            self.db.execute('UPDATE schedules SET next_at=?,enabled=?,last_error=NULL WHERE id=?',
                            (next_at, int(interval is not None), job['id']))
        if job['id'] in self.active.values():
            return
        run_id = uuid.uuid4().hex
        try:
            settings = self.settings.select(job['model_id']) if job['model_id'] else self.settings.load()
            if not settings.get('model') or not settings.get('api_key'):
                raise ValueError('请先配置模型和 API Key')
            self.active[run_id] = job['id']
            self.processor.submit(run_id=run_id, session_id=job['session_id'], prompt=job['prompt'],
                                  history=[], model=self.model_factory(settings), workdir=self.workspace,
                                  model_id=job['model_id'])
        except Exception as exc:
            self.active.pop(run_id, None)
            log.exception('Scheduled task dispatch failed id={}', job['id'])
            with self.db:
                self.db.execute('UPDATE schedules SET last_error=? WHERE id=?', (str(exc)[:500], job['id']))


class SchedulerPlugin(BuiltinPlugin):
    name = 'scheduler'
    provides = ('task.scheduler',)

    def __init__(self, config, *, sessions, execute, model_factory, settings, workspace, lanes):
        super().__init__(config)
        self.args = sessions, execute, model_factory, settings, Path(workspace).resolve(), lanes

    async def setup(self, ctx):
        scheduler = Scheduler(*self.args)
        await scheduler.start()
        ctx.provide('task.scheduler', scheduler)
        ctx.effect(scheduler.close)


Plugin = SchedulerPlugin
