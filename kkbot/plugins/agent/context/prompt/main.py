"""Prompt plugin public entry point and service contracts."""
from ....base import NodePlugin
from ...environment import ENVIRONMENT
from .nodes import create_nodes

PROMPT_NODE = "node.prompt"


class PromptPlugin(NodePlugin):
    name = 'prompt'
    environment_service = ENVIRONMENT
    inject = (ENVIRONMENT,)
    provides = (PROMPT_NODE,)
    factory = staticmethod(create_nodes)
    keys = ('load_prompt',)


Plugin = PromptPlugin
