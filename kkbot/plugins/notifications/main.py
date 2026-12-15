"""Bounded navigation activity. Never retain prompts, answers or tool payloads."""
import asyncio
from uuid import uuid4

from aiohttp import web

from ..base import BuiltinPlugin
from ..creation.main import SESSION_PREFIX
from ..evolution import SESSION_PREFIX as EVOLUTION_PREFIX
from ..messaging.message_processor import TERMINAL_EVENTS

NOTIFICATIONS = 'web.notifications'


class Notifications:
    def __init__(self):
        self.epoch = uuid4().hex
        self.revision = 0
        self.latest = {}
        self.pending = {}
        self.listeners = set()

    def changed(self):
        for wake in self.listeners:
            wake.set()

    def record(self, page, kind, subject=''):
        self.revision += 1
        key = (page, subject)
        self.latest.pop(key, None)
        self.latest[key] = dict(page=page, kind=kind, subject=subject, revision=self.revision)
        # Keep only recent conversations, without evicting other destinations.
        if len(self.latest) > 100:
            oldest = next(k for k in self.latest if k[0] == 'home')
            del self.latest[oldest]
        self.changed()

    def remove_session(self, session):
        if self.latest.pop(('home', session), None):
            self.changed()

    def observe(self, event):
        kind = event.get('type')
        session = event.get('session_id') or ''
        if session.startswith(EVOLUTION_PREFIX):
            return  # Evolution owns its review queue.
        page = 'creation' if session.startswith(SESSION_PREFIX) else 'home'
        run = event.get('run_id')
        if kind in ('approval_request', 'user_question'):
            self.pending[run, event['request_id']] = dict(page=page, kind=kind, subject=session)
            self.changed()
        elif kind in ('approval_resolved', 'user_question_resolved'):
            self.pending.pop((run, event['request_id']), None)
            self.changed()
        elif kind in TERMINAL_EVENTS:
            self.pending = {key: item for key, item in self.pending.items() if key[0] != run}
            if kind == 'cancelled':
                self.changed()
            else:
                self.record(page, kind, session if page == 'home' else '')
        elif kind == 'workspace_files' and event.get('files') and page == 'home':
            self.record('workspace', 'files')
        elif kind == 'tool_result':
            result = event.get('content')
            if not isinstance(result, dict) or result.get('error'):
                return
            if event.get('tool') == 'memory' and result.get('target') == 'knowledge' and result.get('changed'):
                self.record('materials', 'knowledge')
            elif event.get('tool') == 'publish_app' and result.get('app'):
                self.record('kkapps', 'published')

    def snapshot(self):
        return dict(epoch=self.epoch, latest=list(self.latest.values()), pending=list(self.pending.values()))

    async def connect(self, request, sockets):
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=1024)
        await ws.prepare(request)
        sockets.add(ws)
        wake = asyncio.Event()
        self.listeners.add(wake)
        wake.set()

        async def send():
            try:
                while not ws.closed:
                    await wake.wait()
                    wake.clear()
                    await ws.send_json(self.snapshot())
            except ConnectionError:
                await ws.close()

        sender = asyncio.create_task(send())
        try:
            async for _ in ws:
                await ws.close(code=1008)  # Read-only subscription.
        finally:
            self.listeners.discard(wake)
            sockets.discard(ws)
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        return ws


class NotificationsPlugin(BuiltinPlugin):
    name = 'notifications'
    requires = ('message.outbox', 'task.scheduler')
    provides = (NOTIFICATIONS,)

    def __init__(self, config, *, discussion_updates=None):
        super().__init__(config)
        self.discussion_updates = discussion_updates

    def setup(self, ctx):
        feed = Notifications()
        ctx.effect(ctx.get('message.outbox').observe(feed.observe))
        ctx.effect(ctx.get('task.scheduler').on_result(lambda kind: feed.record('schedules', kind)))
        if self.discussion_updates:
            ctx.effect(self.discussion_updates(lambda kind: feed.record('discussion', kind)))
        ctx.provide(NOTIFICATIONS, feed)
