"""Logging plugin public exports.

``get_logger`` is the contract other plugins import; the rest configures the
sinks and is used by this plugin and by entry points that want formatted output
before the runtime is mounted. Loguru's own ``logger`` is deliberately not
re-exported: it would shadow the ``sinks`` submodule and invite callers to
bypass ``get_logger`` and lose the per-plugin colour.
"""
from .main import LoggingPlugin, LoggingService, Plugin
from .sinks import (DEFAULT_LEVEL, DEFAULT_RETENTION, DEFAULT_ROTATION, LEVELS, PALETTE, RESET,
                    StdlibToLoguru, close, color_for, configure, get_logger, intercept_stdlib,
                    status)

__all__ = ['DEFAULT_LEVEL', 'DEFAULT_RETENTION', 'DEFAULT_ROTATION', 'LEVELS', 'PALETTE', 'RESET',
           'LoggingPlugin', 'LoggingService', 'Plugin', 'StdlibToLoguru', 'close', 'color_for',
           'configure', 'get_logger', 'intercept_stdlib', 'status']
