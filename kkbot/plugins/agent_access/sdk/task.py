"""Per-run Cordis composition for the public Agent interface."""
import json
from importlib.resources import files

from ....contracts import Result
from ...agent.context import ContextPlugin
from ...agent.environment import ENVIRONMENT
from ...agent.flow import FlowPlugin
from ...agent.loop import LoopPlugin
from ...agent.orchestrator import OrchestratorPlugin
from ...agent.round_orchestrator import RoundOrchestratorPlugin
from ...agent.task_modes import TASK_MODE_GUIDANCE
from ...agent.tools import ToolsPlugin
from ...agent.tools.ask_user import AskUserToolPlugin
from ...agent.tools.create_plan import PLAN_HANDOFF
from ...agent.tools.files import WorkspaceFilesPlugin
from ...agent.tools.workspace import WorkspaceToolPlugin
from ...base import BuiltinPlugin
from ...model import ModelPlugin


class AccessOrchestrator(OrchestratorPlugin):
    name = 'access-orchestrator'
    requires = tuple('node.' + step for step in ('start', 'prompt', 'tools', 'context', 'loop', 'end'))


class AccessTask(BuiltinPlugin):
    name = 'access-task'
    requires = (ENVIRONMENT, 'node.bash', 'tool.registry')
    provides = ('node.prompt', TASK_MODE_GUIDANCE, PLAN_HANDOFF, 'node.tool_execution')

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        dispatch = ctx.get('node.bash')
        guidance = files(__package__).joinpath('guidance.md').read_text(encoding='utf-8')

        async def prompt(_):
            return Result(set={'system_prompt': guidance, 'memory': ''})

        async def execute(state):
            for call in state['last_model_result']['tool_calls']:
                fn = call['function']
                name = fn['name']
                if name not in config.allowed_tools:
                    reason = 'input_required' if name == 'ask_user' else 'permission_denied'
                    raise AccessStop(reason, name)
                if config.confirm and name != 'ask_user':
                    try:
                        args = json.loads(fn['arguments'])
                    except ValueError:
                        continue  # The dispatcher returns its normal validation error.
                    if await config.confirm(name, args) is not True:
                        raise AccessStop('permission_denied', name)
            return await dispatch(state)

        ctx.provide('node.prompt', prompt)
        ctx.provide(TASK_MODE_GUIDANCE, '')
        ctx.provide(PLAN_HANDOFF, lambda: None)
        ctx.provide('node.tool_execution', execute)


class AccessStop(Exception):
    def __init__(self, reason, tool):
        super().__init__(reason)
        self.reason, self.tool = reason, tool


TASK_PLUGINS = (AccessTask, AccessOrchestrator, ContextPlugin, FlowPlugin, ModelPlugin,
                ToolsPlugin, RoundOrchestratorPlugin, LoopPlugin)


def task_plugins(tools):
    plugins = list(TASK_PLUGINS)
    if 'read_file' in tools:
        plugins.append(WorkspaceFilesPlugin)
    if 'write_file' in tools:
        plugins.append(WorkspaceToolPlugin)
    if 'ask_user' in tools:
        plugins.append(AskUserToolPlugin)
    return plugins
