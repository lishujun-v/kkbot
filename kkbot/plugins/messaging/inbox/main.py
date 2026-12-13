"""Fair scheduling with serial execution within each session lane."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from ...observability.logging import get_logger
from ...base import BuiltinPlugin

log = get_logger(__name__)


@dataclass
class SessionLane:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    count: int = 0


class SessionBusyError(ValueError):
    pass


class Inbox:
    def __init__(self, capacity=16, lanes=None):
        self.capacity = capacity
        self.lanes = {} if lanes is None else lanes
        self.default_session = object()
        self.tasks = {}
        self.admissions = {}
        self.closed = False

    @property
    def ids(self):
        return self.tasks.keys()

    def _release_lane(self, key, lane):
        lane.count -= 1
        if not lane.count:
            del self.lanes[key]

    @asynccontextmanager
    async def maintain_session(self, session_id):
        """Start maintenance only on an idle session; newly admitted tasks wait."""
        if session_id in self.lanes:
            raise SessionBusyError('请等待当前会话的任务或命令完成')
        lane = self.lanes[session_id] = SessionLane(count=1)
        try:
            async with lane.lock:
                yield
        finally:
            self._release_lane(session_id, lane)

    def submit(self, run_id, run, session_id=None):
        """Compatibility API for callers that enqueue an async callback."""
        async def consume_callback(callback):
            await callback()
        return self.submit_message(run_id, run, consume_callback, session_id)

    def submit_message(self, run_id, message, handler, session_id=None, *, admission_scope=None):
        """Admit a message for ordered consumption within its session lane."""
        if self.closed:
            raise ValueError('任务队列已关闭')
        if run_id in self.tasks:
            raise ValueError('任务 ID 重复')
        key = session_id or self.default_session
        admitted = self.admissions.get(admission_scope, 0)
        if admitted >= self.capacity + 1:
            raise ValueError('消息队列已满，请稍后再试')
        lane = self.lanes.setdefault(key, SessionLane())
        ahead = lane.count
        if ahead >= self.capacity + 1:
            raise ValueError('会话队列已满，请稍后再试')
        lane.count += 1
        self.admissions[admission_scope] = admitted + 1

        async def consume():
            async with lane.lock:
                try:
                    await handler(message)
                except Exception:
                    log.exception('Inbox task failed run_id={}', run_id)

        def release(task):
            self.tasks.pop(run_id)
            remaining = self.admissions[admission_scope] - 1
            if remaining:
                self.admissions[admission_scope] = remaining
            else:
                del self.admissions[admission_scope]
            self._release_lane(key, lane)

        task = asyncio.create_task(consume())
        self.tasks[run_id] = task
        task.add_done_callback(release)
        return ahead

    async def close(self):
        self.closed = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def wait(self):
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    def cancel(self, run_id):
        task = self.tasks.get(run_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True


class InboxPlugin(BuiltinPlugin):
    name = 'inbox'
    provides = ('message.inbox',)

    def __init__(self, config, *, lanes=None):
        super().__init__(config)
        self.lanes = lanes

    def setup(self, ctx):
        inbox = Inbox(lanes=self.lanes)
        ctx.provide('message.inbox', inbox)
        ctx.effect(inbox.close)
