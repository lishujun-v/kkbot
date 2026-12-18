"""Persistent, server-owned scheduled agent tasks."""
import asyncio
import json
import math
import time
import uuid
from pathlib import Path

from ..observability.logging import get_logger
from ..base import BuiltinPlugin
from ..messaging.inbox import Inbox
from ..messaging.outbox import Outbox
from ..messaging.message_processor import MessageProcessor, TERMINAL_EVENTS

log = get_logger(__name__)
SCHEDULER = 'task.scheduler'
JOB_COLUMNS = ('id', 'session_id', 'prompt', 'model_id', 'next_at', 'interval_seconds',
               'enabled', 'last_error', 'last_result', 'finished_at')
JOB_QUERY = '''SELECT id,session_id,prompt,model_id,next_at,interval_seconds,
               enabled,last_error,kind,finished_at
               FROM schedules LEFT JOIN schedule_results ON job_id=id'''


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
        self.listeners = set()
        self.db.execute('''CREATE TABLE IF NOT EXISTS schedules (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL, prompt TEXT NOT NULL,
            model_id TEXT, next_at REAL NOT NULL, interval_seconds REAL,
            enabled INTEGER NOT NULL DEFAULT 1, last_error TEXT)''')
        self.db.execute("""CREATE TABLE IF NOT EXISTS schedule_results (
            job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, finished_at REAL NOT NULL)""")
        self.db.commit()

    def on_result(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def _finish(self, job_id, kind, error=None):
        with self.db:
            if not self.db.execute('UPDATE schedules SET last_error=? WHERE id=?',
                                   (error, job_id)).rowcount:
                return
            self.db.execute('INSERT OR REPLACE INTO schedule_results VALUES (?,?,?)',
                            (job_id, kind, time.time()))
        for listener in tuple(self.listeners):
            listener(kind)

    def list(self):
        return [dict(zip(JOB_COLUMNS, row)) for row in self.db.execute(JOB_QUERY + ' ORDER BY next_at')]

    def page(self, after, limit):
        return [dict(zip(JOB_COLUMNS, row)) for row in self.db.execute(
            JOB_QUERY + ' WHERE id>? ORDER BY id LIMIT ?', (after, limit))]

    def get(self, job_id):
        row = self.db.execute(JOB_QUERY + ' WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise KeyError('定时任务不存在')
        return dict(zip(JOB_COLUMNS, row))

    def _validate(self, payload):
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
        return prompt, float(when), interval, model_id

    def create(self, payload):
        prompt, when, interval, model_id = self._validate(payload)
        job_id = uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO schedules VALUES (?,?,?,?,?,?,1,NULL)',
                            (job_id, 'schedule-' + job_id, prompt, model_id, when, interval))
        self.wakeup.set()
        return self.get(job_id)

    def update(self, job_id, payload):
        job = self.get(job_id)
        prompt, when, interval, _ = self._validate(dict(payload, model_id=job['model_id']))
        with self.db:
            self.db.execute('UPDATE schedules SET prompt=?,next_at=?,interval_seconds=? WHERE id=?',
                            (prompt, when, interval, job_id))
        self.wakeup.set()

    @staticmethod
    def _next_occurrence(job, now):
        when, interval = job['next_at'], job['interval_seconds']
        return when + (math.floor((now - when) / interval) + 1) * interval

    def set_enabled(self, job_id, enabled):
        job = self.get(job_id)
        when, now = job['next_at'], time.time()
        if enabled and not job['enabled'] and when <= now:
            if job['interval_seconds'] is None:
                return False
            when = self._next_occurrence(job, now)
        with self.db:
            self.db.execute('UPDATE schedules SET next_at=?,enabled=? WHERE id=?',
                            (when, int(enabled), job_id))
        self.wakeup.set()
        return True

    def is_active(self, job_id):
        return job_id in self.active.values()

    def run_now(self, job_id):
        job = self.get(job_id)
        if self.is_active(job_id):
            return 'active'
        now = time.time()
        if job['enabled'] and (job['interval_seconds'] is None or job['next_at'] <= now):
            self._advance(job, now)
        admitted = self._dispatch(job)
        self.wakeup.set()
        return 'ok' if admitted else 'dispatch_failed'

    def delete(self, job_id):
        with self.db:
            if not self.db.execute('DELETE FROM schedules WHERE id=?', (job_id,)).rowcount:
                raise KeyError('定时任务不存在')
            self.db.execute('DELETE FROM schedule_results WHERE job_id=?', (job_id,))
        self.wakeup.set()

    async def handle(self, request):
        from aiohttp import web
        if request.method == 'GET':
            return web.json_response({'schedules': self.list()})
        if request.method == 'DELETE':
            try:
                self.delete(request.match_info['schedule_id'])
            except KeyError:
                return web.json_response({'error': '定时任务不存在'}, status=404)
            return web.json_response({'ok': True})
        try:
            return web.json_response(self.create(await request.json()), status=201)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def start(self):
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
            kind = event.get('type')
            if kind in TERMINAL_EVENTS:
                job_id = self.active.pop(event.get('run_id'), None)
                if job_id:
                    error = str(event.get('message') or '执行失败')[:500] if kind == 'error' else None
                    self._finish(job_id, kind, error)

    async def _run(self):
        while True:
            self.wakeup.clear()
            now = time.time()
            due = [job for job in self.list() if job['enabled'] and job['next_at'] <= now]
            for job in due:
                self._advance(job, now)
                if not self.is_active(job['id']):
                    self._dispatch(job)
            pending = [job['next_at'] for job in self.list() if job['enabled']]
            delay = max(0.05, min(60, min(pending) - time.time())) if pending else 60
            try:
                await asyncio.wait_for(self.wakeup.wait(), delay)
            except asyncio.TimeoutError:
                pass

    def _advance(self, job, now):
        interval = job['interval_seconds']
        # Skip missed intervals and never replay an already dispatched occurrence.
        next_at = self._next_occurrence(job, now) if interval else job['next_at']
        with self.db:
            self.db.execute('UPDATE schedules SET next_at=?,enabled=? WHERE id=?',
                            (next_at, int(interval is not None), job['id']))

    def _dispatch(self, job):
        run_id = uuid.uuid4().hex
        try:
            settings = self.settings.select(job['model_id']) if job['model_id'] else self.settings.load()
            if not settings.get('model') or not settings.get('api_key'):
                raise ValueError('请先配置模型和 API Key')
            self.active[run_id] = job['id']
            self.processor.submit(run_id=run_id, session_id=job['session_id'], prompt=job['prompt'],
                                  history=[], model=self.model_factory(settings), workdir=self.workspace,
                                  model_id=job['model_id'])
            return True
        except Exception as exc:
            self.active.pop(run_id, None)
            log.exception('Scheduled task dispatch failed id={}', job['id'])
            self._finish(job['id'], 'error', str(exc)[:500])
            return False


class SchedulerPlugin(BuiltinPlugin):
    name = 'scheduler'
    provides = (SCHEDULER,)
    web_routes = (
        ('GET', '/api/schedules', 'task.scheduler', 'handle'),
        ('POST', '/api/schedules', 'task.scheduler', 'handle'),
        ('DELETE', '/api/schedules/{schedule_id}', 'task.scheduler', 'handle'),
    )

    def __init__(self, config, *, sessions, execute, model_factory, settings, workspace, lanes):
        super().__init__(config)
        self.args = sessions, execute, model_factory, settings, Path(workspace).resolve(), lanes

    async def setup(self, ctx):
        scheduler = Scheduler(*self.args)
        await scheduler.start()
        ctx.provide(SCHEDULER, scheduler)
        ctx.effect(scheduler.close)


Plugin = SchedulerPlugin
