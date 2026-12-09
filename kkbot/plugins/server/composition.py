"""Plugins mounted in the Web Server's Cordis runtime and their init arguments."""
from ..agent.tools.ask_user import QuestionBrokerPlugin
from ..approval import ApprovalPlugin
from ..artifacts import ArtifactsPlugin
from ..kkapps import KKAppsPlugin
from ..kkapps.preview import PreviewPlugin
from ..messaging.inbox import InboxPlugin
from ..messaging.message_processor import MessageProcessorPlugin
from ..messaging.outbox import OutboxPlugin
from ..scheduler import SchedulerPlugin
from ..sessions.commands import SessionCommandsPlugin
from ..workbench import WorkbenchPlugin
from ..workbench.task_board import TaskBoardPlugin


SERVER_PLUGINS = {
    KKAppsPlugin: ('apps',),
    PreviewPlugin: (),
    ArtifactsPlugin: ('workspace',),
    SchedulerPlugin: ('sessions', 'execute', 'model_factory', 'settings', 'workspace', 'lanes'),
    WorkbenchPlugin: ('workspace', 'resolve_workspace'),
    TaskBoardPlugin: ('workspace',),
    InboxPlugin: ('lanes',),
    SessionCommandsPlugin: ('sessions', 'settings', 'model_factory'),
    OutboxPlugin: ('routed',),
    ApprovalPlugin: (),
    QuestionBrokerPlugin: (),
    MessageProcessorPlugin: ('execute', 'sessions'),
}
