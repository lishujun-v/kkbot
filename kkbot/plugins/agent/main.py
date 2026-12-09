"""Public entry for the agent plugin."""

from ..base import Plugin


class AgentPlugin(Plugin):
    name = 'agent'
    inject = ()
    provides = ('agent',)

    def setup(self, ctx):
        from .service import run_agent
        ctx.provide('agent', run_agent)

__all__ = ['AgentPlugin']
