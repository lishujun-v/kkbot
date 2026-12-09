"""Built-in plugins. Each package can also be imported independently."""
from importlib import import_module
from ._legacy_imports import install_aliases

install_aliases()

_EXPORTS = {
    'Plugin': 'base',
    'SettingsPlugin': 'settings',
    'ModelServicePlugin': 'model',
    'ContextPlugin': 'agent.context',
    'SkillsServicePlugin': 'agent.context.skills',
    'ToolsPlugin': 'agent.tools',
    'ToolExecutorPlugin': 'agent.tools.executor',
    'WorkspaceFilesPlugin': 'agent.tools.files',
    'WorkspaceToolPlugin': 'agent.tools.workspace',
    'WorkspaceSearchPlugin': 'agent.tools.search',
    'WebSearchPlugin': 'agent.tools.web_search',
    'CatalogPlugin': 'agent.tools.catalog',
    'InboxPlugin': 'messaging.inbox',
    'BashToolPlugin': 'agent.tools.bash',
    'AskUserToolPlugin': 'agent.tools.ask_user',
    'QuestionBrokerPlugin': 'agent.tools.ask_user',
    'AgentPlugin': 'agent',
    'TracePlugin': 'observability.trace',
    'ServerPlugin': 'server',
    'EnvironmentPlugin': 'agent.environment',
    'PromptPlugin': 'agent.context.prompt',
    'MemoryPlugin': 'agent.context.memory',
    'SkillsPlugin': 'agent.context.skills',
    'FlowPlugin': 'agent.flow',
    'ModelPlugin': 'model',
    'LoopPlugin': 'agent.loop',
    'PlannerPlugin': 'agent.planner',
    'PlanExecutorPlugin': 'agent.plan_executor',
    'StrategyPlugin': 'agent.strategy',
    'RoundOrchestratorPlugin': 'agent.round_orchestrator',
    'SubagentPlugin': 'agent.subagent',
    'ScheduleToolPlugin': 'scheduler.tool',
    'OutboxPlugin': 'messaging.outbox',
    'ApprovalPlugin': 'approval',
    'MessageProcessorPlugin': 'messaging.message_processor',
    'OrchestratorPlugin': 'agent.orchestrator',
}
__all__ = [*_EXPORTS, 'DEFAULT_PLUGINS']


def __getattr__(name):
    if name == 'DEFAULT_PLUGINS':
        from .agent.composition import DEFAULT_PLUGINS
        return DEFAULT_PLUGINS
    if name in _EXPORTS:
        return getattr(import_module(f'{__name__}.{_EXPORTS[name]}'), name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
