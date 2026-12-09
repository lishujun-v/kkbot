"""Public entry for the settings plugin."""

from ..base import Plugin
from .paths import AppPaths
from .store import SettingsStore


class SettingsPlugin(Plugin):
    name = 'settings'
    inject = ()
    provides = ('settings',)

    def setup(self, ctx):
        ctx.provide('settings', SettingsStore(AppPaths.default().settings))

__all__ = ['SettingsPlugin']
