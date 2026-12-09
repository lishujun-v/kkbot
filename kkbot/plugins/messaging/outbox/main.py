"""Ordered event delivery to queues or run subscribers."""
import asyncio

from ...base import BuiltinPlugin


class Outbox:
    def __init__(self, *, routed=False):
        self._queue = None if routed else asyncio.Queue()
        self._subscribers = {}

    def subscribe(self, run_id, publish):
        self._subscribers.setdefault(run_id, set()).add(publish)

    def unsubscribe(self, run_id, publish):
        subscribers = self._subscribers.get(run_id)
        if subscribers is not None:
            subscribers.discard(publish)
            if not subscribers:
                del self._subscribers[run_id]

    def publish(self, event):
        if self._queue is not None:
            self._queue.put_nowait(event)
        else:
            for publish in tuple(self._subscribers.get(event['run_id'], ())):
                publish(event)

    async def receive(self):
        return await self._queue.get()


class OutboxPlugin(BuiltinPlugin):
    name = 'outbox'
    provides = ('message.outbox',)

    def __init__(self, config, *, routed=False):
        super().__init__(config)
        self.routed = routed

    def setup(self, ctx):
        ctx.provide('message.outbox', Outbox(routed=self.routed))


Plugin = OutboxPlugin
