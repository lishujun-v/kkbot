"""Memory plugin public entry point and service contracts."""
from ....base import NodePlugin
from ...environment import ENVIRONMENT
from .nodes import create_nodes

MEMORY_NODE = "node.memory"


class MemoryPlugin(NodePlugin):
    name = 'memory'
    environment_service = ENVIRONMENT
    inject = (ENVIRONMENT,)
    provides = (MEMORY_NODE,)
    factory = staticmethod(create_nodes)
    keys = ('load_memory',)


Plugin = MemoryPlugin
