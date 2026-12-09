"""Flow plugin public entry point and service contracts."""
from ...base import NodePlugin
from ..environment import ENVIRONMENT
from ..task_modes import TASK_MODE_GUIDANCE
from .nodes import create_nodes

START_NODE = "node.start"
CONTEXT_NODE = "node.context"
GATE_NODE = "node.gate"
ROUTE_NODE = "node.route"
END_NODE = "node.end"


class FlowPlugin(NodePlugin):
    name = 'flow'
    environment_service = ENVIRONMENT
    inject = (ENVIRONMENT, 'context.prepare', TASK_MODE_GUIDANCE)
    provides = (START_NODE, CONTEXT_NODE, GATE_NODE, ROUTE_NODE, END_NODE)
    def setup(self, ctx):
        config, model = ctx.get(ENVIRONMENT)
        nodes = create_nodes(config, model, ctx.get('context.prepare'), ctx.get(TASK_MODE_GUIDANCE),
                             lambda state: ctx.serial('context.guidance', state))
        for key, service in zip(('start', 'context', 'gate', 'route', 'end'), self.provides):
            ctx.provide(service, nodes[key])


Plugin = FlowPlugin
