"""Loguru sinks, per-plugin colours and the standard-library bridge.

This is the logging plugin's own implementation. It depends on nothing else in
kkbot: other plugins reach it through ``from ..observability.logging import
get_logger``, which is a public contract import and has no side effects, so no
plugin has to declare a service dependency just to write a log line.

Every logger created here carries the plugin it belongs to and a stable colour,
which is what makes a busy server transcript readable: the same plugin is
always printed in the same colour.
"""
from __future__ import annotations

import contextlib
import logging
import os
import sys
from pathlib import Path
from zlib import crc32

from loguru import logger

# The 256-colour cube without greys and without its dark end, which would read as
# plain text. A wide palette is what keeps every built-in plugin distinguishable;
# a logger outside that set may still share one, which the printed label resolves.
PALETTE = tuple(sorted({16 + 36 * red + 6 * green + blue
                        for red in range(6) for green in range(6) for blue in range(6)
                        if max(red, green, blue) >= 3 and red != green}))
RESET = '\x1b[0m'
LEVELS = ('TRACE', 'DEBUG', 'INFO', 'SUCCESS', 'WARNING', 'ERROR', 'CRITICAL')
DEFAULT_LEVEL = 'INFO'
DEFAULT_ROTATION = '10 MB'
DEFAULT_RETENTION = 5

KKBOT_PLUGINS = 'kkbot.plugins.'
KKBOT_PACKAGE = 'kkbot.'
# This module lives in kkbot/plugins/observability/logging/, so two levels up is
# the plugin root used to tell a grouping directory from an actual plugin.
PLUGINS_DIR = Path(__file__).resolve().parents[2]

# Records already forwarded by the bridge must not be re-emitted when another
# handler propagates them to the root logger.
FORWARDED = '_kkbot_loguru'

_state = {'handlers': [], 'intercept': None, 'level': None, 'color': None, 'signature': None}


def _plugin_namespaces():
    """Directories that only group nested plugins, so they are not a plugin itself."""
    try:
        return {path.name for path in PLUGINS_DIR.iterdir()
                if path.is_dir() and not (path / 'main.py').exists()}
    except OSError:  # An unusual installation layout still has to log something.
        return set()


NAMESPACES = _plugin_namespaces()


def _identity(name):
    """Return ``(group, origin)`` for a module, plugin or logger name.

    ``origin`` is what gets printed and ``group`` is what the colour is keyed
    on: one colour per plugin, while plugins nested under a grouping directory
    such as ``observability`` keep distinguishable colours.
    """
    if not isinstance(name, str):
        name = ''
    if name.startswith(KKBOT_PLUGINS):
        tail = name[len(KKBOT_PLUGINS):]
    elif name.startswith(KKBOT_PACKAGE):
        tail = name[len(KKBOT_PACKAGE):]
    else:
        tail = name
    parts = [part for part in tail.split('.') if part and part != 'main']
    if not parts:
        return 'kkbot', 'kkbot'
    group = '.'.join(parts[:2]) if parts[0] in NAMESPACES else parts[0]
    return group, '.'.join(parts[:2])


def color_for(name):
    """Return the ANSI escape assigned to a plugin, stable across restarts."""
    group, _ = _identity(name)
    # crc32 rather than hash(), whose string salt changes per process, and shifted
    # because the low bits correlate for the short names used here.
    return f'\x1b[38;5;{PALETTE[(crc32(group.encode()) >> 3) % len(PALETTE)]}m'


def get_logger(name):
    """Return the loguru logger tagged with the identity of ``name``.

    ``name`` is normally ``__name__``; a plugin may pass its own name to group
    several modules under one label.
    """
    group, origin = _identity(name)
    return logger.bind(plugin=group, origin=origin, color=color_for(group))


def _format(color=True):
    time = '<dim>{time:HH:mm:ss.SSS}</dim>' if color else '{time:HH:mm:ss.SSS}'
    level = '<level>{level: <7}</level>' if color else '{level: <7}'
    origin = f'{{extra[color]}}{{extra[origin]}}{RESET}' if color else '{extra[origin]}'
    message = '<level>{message}</level>' if color else '{message}'
    return f'{time} | {level} | {origin} | {message}'


class StdlibToLoguru(logging.Handler):
    """Forward standard-library records, including third-party ones, into loguru."""
    terminator = ''

    def emit(self, record):
        if getattr(record, FORWARDED, False):
            return
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = sys._getframe(0), 2
        while frame is not None and depth < 10:
            if frame.f_code.co_filename != logging._srcfile:
                break
            frame, depth = frame.f_back, depth + 1
        logger.bind(plugin='stdlib', origin=record.name, color=color_for(record.name)).opt(
            depth=depth, exception=record.exc_info).log(level, record.getMessage())


def intercept_stdlib():
    """Route the standard-library logging tree into loguru.

    Third-party libraries such as aiohttp keep using :mod:`logging`; without
    this bridge their output bypasses the configured format and colours. Child
    loggers are left at NOTSET so the root level alone decides what is emitted.
    """
    root = logging.getLogger()
    handler = _state['intercept']
    if handler is None:
        handler = StdlibToLoguru()
        handler.setFormatter(logging.Formatter('%(message)s'))
        root.addHandler(handler)
        _state['intercept'] = handler
    return handler


def _level(value):
    if isinstance(value, int):
        return value
    text = str(value or DEFAULT_LEVEL).strip().upper()
    return text if text in LEVELS else DEFAULT_LEVEL


def _tty(stream):
    """Colour only when the destination is a terminal and nothing asked otherwise."""
    if os.environ.get('NO_COLOR'):
        return False
    if os.environ.get('KKBOT_LOG_COLOR', '').lower() in {'0', 'false', 'no'}:
        return False
    if os.environ.get('KKBOT_LOG_COLOR', '').lower() in {'1', 'true', 'yes'}:
        return True
    try:
        return bool(stream.isatty())
    except Exception:
        return False


def configure(*, level=DEFAULT_LEVEL, color=None, file=None, rotation=DEFAULT_ROTATION,
              retention=DEFAULT_RETENTION, diagnose=False, backtrace=False, stream=None):
    """Install the loguru sinks; safe to call more than once.

    ``stream`` is the console sink and defaults to stderr; a test or an entry
    point may pass another text stream. ``color`` defaults to auto-detection on
    that stream. ``diagnose`` stays off because captured variables can carry
    model payloads and credentials.
    """
    stream = sys.stderr if stream is None else stream
    color = _tty(stream) if color is None else bool(color)
    file_path = None
    if isinstance(file, (str, os.PathLike)) and str(file).strip():
        file_path = Path(os.path.expanduser(str(file))).resolve()
        # User data under ~/.kkbot stays owner-only, as everywhere else.
        file_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    signature = (_level(level), color, str(file_path), bool(diagnose), bool(backtrace))
    if signature == _state['signature'] and _state['handlers']:
        return _state['handlers']
    close()
    _state['signature'] = signature

    # Unbound loggers, including loguru used directly, still render correctly.
    logger.configure(extra={'plugin': 'kkbot', 'origin': 'kkbot', 'color': color_for('kkbot')})
    # Drop loguru's built-in handler as well, otherwise every line is printed twice.
    logger.remove()
    common = {'level': _level(level), 'enqueue': False, 'backtrace': bool(backtrace),
              'diagnose': bool(diagnose), 'catch': True}
    _state['level'], _state['color'] = _level(level), color
    _state['handlers'].append(logger.add(stream, format=_format(color), colorize=color, **common))
    if file_path is not None:
        # loguru creates the file with the process umask, so claim the mode first.
        os.close(os.open(file_path, os.O_WRONLY | os.O_CREAT, 0o600))
        # A file never carries colour codes, so it gets its own plain format.
        _state['handlers'].append(logger.add(file_path, format=_format(False), colorize=False,
                                             rotation=rotation, retention=retention,
                                             encoding='utf-8', **common))
    intercept_stdlib()
    # Library noise would bury the application output, so only a verbose run
    # lets third-party records through the bridge.
    logging.getLogger().setLevel(logging.DEBUG if _state['level'] in {'TRACE', 'DEBUG'} else logging.WARNING)
    return _state['handlers']


def status():
    """Return the effective sink configuration, for inspection and tests."""
    return {'level': _state['level'], 'color': _state['color'],
            'handlers': len(_state['handlers']), 'intercept': _state['intercept'] is not None}


def close():
    """Remove the sinks and the standard-library bridge added by this module."""
    for handler_id in _state['handlers']:
        with contextlib.suppress(ValueError):
            logger.remove(handler_id)
    _state['handlers'] = []
    _state['signature'] = None
    handler = _state['intercept']
    if handler is not None:
        logging.getLogger().removeHandler(handler)
        handler.close()
        _state['intercept'] = None
    _state['level'] = _state['color'] = None
    # Never leave the process with no sink at all: a stray log after teardown
    # should still surface instead of disappearing silently.
    with contextlib.suppress(Exception):
        logger.add(sys.stderr, level='WARNING')


__all__ = ['LEVELS', 'PALETTE', 'RESET', 'StdlibToLoguru', 'close', 'color_for', 'configure',
           'get_logger', 'intercept_stdlib', 'status']
