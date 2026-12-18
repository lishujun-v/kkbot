"""Plugins used by the default per-task Cordis runtime."""
from ..model import ModelPlugin
from ..kkapps.authoring import AppAuthoringPlugin
from ..observability.trace import TracePlugin
from ..scheduler.tool import ScheduleToolPlugin
from .code_workflows import CodeWorkflowsPlugin
from .context import ContextPlugin
from .context.memory import MemoryPlugin
from .context.prompt import PromptPlugin
from .context.skills import SkillsPlugin
from .environment import EnvironmentPlugin
from .flow import FlowPlugin
from .loop import LoopPlugin
from .orchestrator import OrchestratorPlugin
from .plan_executor import PlanExecutorPlugin
from .planner import PlannerPlugin
from .round_orchestrator import RoundOrchestratorPlugin
from .strategy import StrategyPlugin
from .subagent import SubagentPlugin
from .task_modes import TaskModesPlugin
from .tools import ToolsPlugin
from .tools.ask_user import AskUserToolPlugin
from .tools.bash import BashToolPlugin
from .tools.browser import BrowserToolPlugin
from .tools.create_plan import CreatePlanToolPlugin
from .tools.executor import ToolExecutorPlugin
from .tools.files import WorkspaceFilesPlugin
from .tools.search import WorkspaceSearchPlugin
from .tools.web_search import WebSearchPlugin
from .tools.workspace import WorkspaceToolPlugin


CONTEXT_PLUGINS = (PromptPlugin, MemoryPlugin, SkillsPlugin)
TOOL_PLUGINS = (
    ToolsPlugin, BashToolPlugin, AskUserToolPlugin, CreatePlanToolPlugin,
    WorkspaceFilesPlugin, WorkspaceToolPlugin, WorkspaceSearchPlugin,
    BrowserToolPlugin, WebSearchPlugin, SubagentPlugin, ScheduleToolPlugin, ToolExecutorPlugin,
)
WORKFLOW_PLUGINS = (ContextPlugin, TaskModesPlugin, CodeWorkflowsPlugin, AppAuthoringPlugin)
EXECUTION_PLUGINS = (
    FlowPlugin, ModelPlugin, RoundOrchestratorPlugin, LoopPlugin, PlannerPlugin,
    PlanExecutorPlugin, StrategyPlugin, OrchestratorPlugin,
)
DEFAULT_PLUGINS = CONTEXT_PLUGINS + TOOL_PLUGINS + WORKFLOW_PLUGINS + EXECUTION_PLUGINS


def task_plugin_classes(plugins=None):
    return (EnvironmentPlugin, *(DEFAULT_PLUGINS if plugins is None else plugins), TracePlugin)
