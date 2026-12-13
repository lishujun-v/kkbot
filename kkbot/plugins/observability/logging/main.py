"""Public entry for the logging plugin: colour the whole application's output."""
from ...base import Plugin
from .sinks import (DEFAULT_LEVEL, DEFAULT_RETENTION, DEFAULT_ROTATION, LEVELS, close, configure,
                     status)


class LoggingService:
    """The effective log configuration, plus a way to change it at runtime."""
    def __init__(self, options):
        self.options = dict(options)

    def status(self):
        effective = status()
        for key in ('file', 'rotation', 'retention'):
            effective[key] = self.options.get(key)
        return effective

    def reconfigure(self, **overrides):
        """Re-apply the plugin configuration with ``overrides`` on top of it."""
        self.options.update({key: value for key, value in overrides.items() if value is not None})
        return configure(**self.options)


class LoggingPlugin(Plugin):
    """Install the loguru sinks once, before any plugin that logs is mounted.

    The plugin owns the sinks: ``setup`` turns ``config.yaml`` into them and the
    registered effect tears them down on unmount. Other plugins only import
    :func:`get_logger` from this package, which is a side-effect-free contract
    import, so none of them depends on this service being mounted.
    """
    name = 'logging'
    provides = ('logging',)
    config_schema = {
        'type': 'object',
        'properties': {
            'level': {'type': 'string', 'enum': list(LEVELS)},
            'color': {'type': ['boolean', 'null']},
            'file': {'type': ['string', 'null'], 'minLength': 1},
            'rotation': {'type': 'string', 'minLength': 1},
            'retention': {'type': 'integer', 'minimum': 1},
            'backtrace': {'type': 'boolean'},
            'diagnose': {'type': 'boolean'},
        },
        'additionalProperties': False,
    }

    def setup(self, ctx):
        options = {'level': self.config.get('level', DEFAULT_LEVEL),
                   'color': self.config.get('color'),
                   'file': self.config.get('file'),
                   'rotation': self.config.get('rotation', DEFAULT_ROTATION),
                   'retention': self.config.get('retention', DEFAULT_RETENTION),
                   'diagnose': bool(self.config.get('diagnose', False)),
                   'backtrace': bool(self.config.get('backtrace', False))}
        configure(**options)
        ctx.effect(close)
        ctx.provide('logging', LoggingService(options))


Plugin = LoggingPlugin

__all__ = ['LoggingPlugin', 'LoggingService', 'Plugin']
