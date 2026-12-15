"""Register the discussion HTTP capability with Cordis."""
from ..base import BuiltinPlugin
from .http import install_routes
from .service import Discussions


class DiscussionPlugin(BuiltinPlugin):
    name = 'discussion'
    requires = ('settings', 'model')
    provides = ('web.discussions',)

    def setup(self, ctx):
        settings = ctx.get('settings')
        model_factory = ctx.get('model')

        def install(app, paths):
            service = Discussions(paths, settings, model_factory)
            install_routes(app, service)
            return service.on_result

        ctx.provide('web.discussions', install)
