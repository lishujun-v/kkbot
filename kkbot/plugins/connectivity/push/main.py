"""Ephemeral per-run subscriptions survive the loss of a mobile connection."""
import asyncio
import re

from ...base import BuiltinPlugin
from ...messaging.message_processor import TERMINAL_EVENTS
from ...observability.logging import get_logger
from ..devices import DEVICES
from .apns import Provider

PUSH = 'mobile.push'
log = get_logger(__name__)


class Push:
    def __init__(self, devices, provider):
        self.devices = devices
        self.provider = provider
        self.watches = {}
        self.jobs = {}

    @property
    def environment(self):
        return self.provider.environment if self.provider else None

    def watch(self, run, key, token):
        if self.provider and isinstance(token, str) and re.fullmatch(r'(?:[0-9a-f]{2}){16,256}', token):
            self.watches[run] = (key, token)

    def discard(self, run):
        self.watches.pop(run, None)
        for job, (_, rid, _) in tuple(self.jobs.items()):
            if rid == run:
                job.cancel()

    def clear(self, device=None):
        for run, (key, _) in tuple(self.watches.items()):
            if device is None or key == device:
                self.watches.pop(run)
        for job, (key, _, _) in tuple(self.jobs.items()):
            if device is None or key == device:
                job.cancel()

    def receive(self, event):
        run = event.get('run_id')
        if run not in self.watches:
            return
        key, token = self.watches[run]
        kind = event.get('type')
        request = event.get('request_id')
        terminal = kind in TERMINAL_EVENTS
        if terminal:
            self.discard(run)
        elif kind in ('approval_resolved', 'user_question_resolved'):
            for job, info in tuple(self.jobs.items()):
                if info == (key, run, request):
                    job.cancel()
            return
        elif kind not in ('approval_request', 'user_question') or not request:
            return
        elif (key, run, request) in self.jobs.values():
            return
        job = asyncio.create_task(self._deliver(key, token, terminal))
        self.jobs[job] = (key, run, request)
        job.add_done_callback(self.jobs.pop)

    async def _deliver(self, key, token, terminal):
        try:
            if not terminal:
                await asyncio.sleep(0.45)
            if self.devices.grant(key):
                status = await self.provider.send(token)
                if status != 200:
                    log.warning('APNs rejected notification HTTP {}', status)
        except Exception:
            log.warning('APNs delivery failed')

    async def close(self):
        self.clear()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        if self.provider:
            await self.provider.close()


class PushPlugin(BuiltinPlugin):
    name = 'mobile-push'
    requires = (DEVICES, 'message.outbox')
    provides = (PUSH,)

    def setup(self, ctx):
        devices = ctx.get(DEVICES)
        provider = None
        if (devices.root / 'apns.json').is_file():
            try:
                provider = Provider(devices.root)
            except Exception:
                log.warning('APNs disabled. Check configuration, key permissions and remote dependencies.')
        service = Push(devices, provider)
        ctx.provide(PUSH, service)
        ctx.effect(service.close)
        ctx.effect(ctx.get('message.outbox').observe(service.receive))


Plugin = PushPlugin
