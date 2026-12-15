"""Ordered event delivery to queues or run subscribers."""
import asyncio

from ...base import BuiltinPlugin


class Outbox:
    def __init__(self, *, routed=False):
        self._queue = None if routed else asyncio.Queue()
        self._subscribers = {}
        self._observers = set()

    def observe(self, callback):
        """Observe live events independently of individual run subscriptions."""
        self._observers.add(callback)
        return lambda: self._observers.discard(callback)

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

        for observer in tuple(self._observers):
            try:
                observer(event)
            except Exception as exc:
                asyncio.get_running_loop().call_exception_handler(
                    {'message': 'Outbox observer failed', 'exception': exc})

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
