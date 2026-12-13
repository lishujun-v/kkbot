"""Background maintenance for cold session events."""
import asyncio
import sqlite3

from ...base import BuiltinPlugin
from ...observability.logging import get_logger

log = get_logger(__name__)


class SessionArchivePlugin(BuiltinPlugin):
    name = 'session-archive'
    requires = ('message.processor',)

    def __init__(self, config, *, sessions):
        super().__init__(config)
        self.sessions = sessions

    def setup(self, ctx):
        if not hasattr(self.sessions, 'archive_batch'):
            return
        processor = ctx.get('message.processor')
        stop = asyncio.Event()

        async def maintain():
            delay = 30
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=delay)
                    return
                except asyncio.TimeoutError:
                    pass
                if processor.running:
                    delay = 10
                    continue
                try:
                    delay = .1 if await asyncio.to_thread(self.sessions.archive_batch) else 600
                except sqlite3.OperationalError as exc:
                    log.warning('会话归档暂缓: {}', exc)
                    delay = 60
                except Exception:
                    log.exception('会话归档失败')
                    delay = 600

        task = asyncio.create_task(maintain(), name=self.name)

        async def close():
            stop.set()
            await task

        ctx.effect(close)


Plugin = SessionArchivePlugin
