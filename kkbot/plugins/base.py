"""Base classes for registered plugins and existing node plugins."""
from abc import ABC, abstractmethod


class Plugin(ABC):
    """Base contract for plugins loaded through the plugin registry."""
    version = '1.0.0'
    api_version = '1'
    config_schema = {'type': 'object', 'additionalProperties': False}
    inject = ()
    requires = ()  # Backward-compatible alias for inject.
    provides = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if 'inject' in cls.__dict__ and 'requires' in cls.__dict__:
            if cls.inject != cls.requires:
                raise TypeError('inject and requires must agree')
        elif 'inject' in cls.__dict__:
            cls.requires = cls.inject
        elif 'requires' in cls.__dict__:
            cls.inject = cls.requires

    def __init__(self, config):
        self.config = config

    @abstractmethod
    def setup(self, ctx):
        """Register capabilities with the plugin-scoped context."""


class ScaffoldPlugin(Plugin):
    """Explicit placeholder: an unfinished service must never appear active."""
    def setup(self, ctx):
        raise NotImplementedError(f'{self.name}: plugin business logic is not implemented')


class BuiltinPlugin(Plugin):
    def __init__(self, config):
        super().__init__(config)
        if config != {}:
            raise ValueError(f'{self.name}: no plugin configuration is supported')


class NodePlugin(BuiltinPlugin):
    factory = None
    keys = ()

    def setup(self, ctx):
        config, model_instance = ctx.get(self.environment_service)
        nodes = self.factory(config, model_instance)
        for key, service in zip(self.keys, self.provides):
            ctx.provide(service, nodes[key])
