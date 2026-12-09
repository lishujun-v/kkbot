from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT
from .registry import ToolRegistry, create_nodes


class ToolsPlugin(BuiltinPlugin):
    name = 'tools'
    inject = (ENVIRONMENT,)
    provides = ('tool.registry', 'node.tools', 'node.bash')

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        registry = ToolRegistry(config)
        nodes = create_nodes(config, registry)
        ctx.provide('tool.registry', registry)
        ctx.provide('node.tools', nodes['load_tools'])
        ctx.provide('node.bash', nodes['bash'])
