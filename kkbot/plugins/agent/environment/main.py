"""Environment plugin public entry point and service contracts."""
from ...base import BuiltinPlugin

ENVIRONMENT = "agent.environment"


class EnvironmentPlugin(BuiltinPlugin):
    """Internal composition root for host-supplied objects, not an entry point."""
    name = 'environment'
    provides = (ENVIRONMENT,)

    def __init__(self, config, *, agent_config, model):
        super().__init__(config)
        self.environment = (agent_config, model)

    def setup(self, ctx):
        ctx.provide(ENVIRONMENT, self.environment)


Plugin = EnvironmentPlugin
