"""Capture loguru output so tests can assert on what the application logged."""
from contextlib import contextmanager
from types import SimpleNamespace

from loguru import logger


@contextmanager
def capture_logs(name=None, level='INFO'):
    """Collect rendered loguru messages while the block runs.

    ``name`` restricts the capture to the module that logged and its children,
    mirroring ``unittest.TestCase.assertLogs``. The returned object exposes
    ``output`` as the list of captured lines.
    """
    output = []

    def sink(message):
        record = message.record
        if name is not None and not (record['name'] == name or record['name'].startswith(f'{name}.')):
            return
        output.append(f'{record["name"]} | {record["level"].name} | {record["message"]}')

    handler = logger.add(sink, level=level, format='{message}', catch=False)
    try:
        yield SimpleNamespace(output=output)
    finally:
        logger.remove(handler)


__all__ = ['capture_logs']
