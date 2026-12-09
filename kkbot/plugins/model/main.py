"""Model plugin public entry point and service contracts."""
from ..base import NodePlugin
from ..agent.environment import ENVIRONMENT
from .nodes import create_nodes

MODEL_NODE = "node.llm"


class ModelPlugin(NodePlugin):
    name = 'model'
    environment_service = ENVIRONMENT
    inject = (ENVIRONMENT, 'context.prepare')
    provides = (MODEL_NODE,)
    def setup(self, ctx):
        config, model = ctx.get(ENVIRONMENT)
        ctx.provide(MODEL_NODE, create_nodes(config, model, ctx.get('context.prepare'))['llm'])


Plugin = ModelPlugin

from ..base import Plugin as PluginBase
from .providers import create_model


class ModelServicePlugin(PluginBase):
    name = 'model'
    inject = ('settings',)
    provides = ('model',)

    def setup(self, ctx):
        ctx.provide('model', create_model)
