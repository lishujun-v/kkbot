"""Public entry for the server plugin."""

from ..base import Plugin


class ServerPlugin(Plugin):
    name = 'server'
    inject = ('settings', 'model', 'agent', 'plugin.inspection', 'session.store', 'web.discussions')
    provides = ('server',)
    config_schema = {
        'type': 'object',
        'properties': {'logo': {'type': 'string', 'minLength': 1}},
        'additionalProperties': False,
    }

    def setup(self, ctx):
        from functools import partial
        from .http import serve
        ctx.provide('server', partial(serve, store=ctx.get('settings'),
                                     model_factory=ctx.get('model'),
                                     agent_run=ctx.get('agent'),
                                     session_factory=ctx.get('session.store'),
                                     inspection=ctx.get('plugin.inspection'),
                                     discussions=ctx.get('web.discussions'),
                                     logo=self.config.get('logo')))

__all__ = ['ServerPlugin']
