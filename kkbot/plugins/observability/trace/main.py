"""Per-task trace plugin and append-only session recording."""
import json
import os
from datetime import datetime, timezone

from ...observability.logging import get_logger
from ...base import BuiltinPlugin

log = get_logger(__name__)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class SessionTrace:
    def __init__(self, workspace, run_id):
        self.stream = None
        self.path = workspace / 'sessions' / f'{run_id}.jsonl' if workspace is not None else None
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            self.stream = os.fdopen(fd, 'w', encoding='utf-8')
            log.info('Session trace: {}', self.path)
        except OSError:
            log.exception('Unable to create session trace')

    def record(self, event):
        if self.stream is None:
            return
        try:
            self.stream.write(json.dumps({'timestamp': timestamp(), **event}, ensure_ascii=False) + '\n')
            self.stream.flush()
        except (OSError, TypeError, ValueError):
            log.exception('Unable to write session trace')
            self.close()

    def close(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None


class TracePlugin(BuiltinPlugin):
    name = 'trace'
    inject = ('agent.environment',)
    provides = ('trace',)

    def setup(self, ctx):
        config, _ = ctx.get('agent.environment')
        workspace = (config.trace_dir or config.workdir) if config.trace_enabled else None
        ctx.provide('trace', lambda run_id: SessionTrace(workspace, run_id))


__all__ = ['TracePlugin']
