"""Personal launcher. The generic web server only supplies lifecycle hooks."""
from ..base import Plugin


class DesktopPlugin(Plugin):
    name = 'desktop'
    requires = ('server',)
    provides = ('desktop.launch',)

    def setup(self, ctx):
        from functools import partial
        from .launcher import launch
        ctx.provide('desktop.launch', partial(launch, ctx.get('server')))
