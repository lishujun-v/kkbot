"""Dispatch model tool calls through the task's tool registry."""
from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT
from .. import create_dispatch


class ToolExecutorPlugin(BuiltinPlugin):
    name = 'tool-executor'
    inject = (ENVIRONMENT, 'tool.registry')
    provides = ('node.tool_execution',)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        async def finished(call, result, step_id):
            await ctx.serial('tool.finished', call, result, step_id)

        ctx.provide('node.tool_execution', create_dispatch(config, ctx.get('tool.registry'), finished))


Plugin = ToolExecutorPlugin
