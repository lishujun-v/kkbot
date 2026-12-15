"""Plugins mounted in the Web Server's Cordis runtime and their init arguments."""
from ..agent.tools.ask_user import QuestionBrokerPlugin
from ..approval import ApprovalPlugin
from ..artifacts import ArtifactsPlugin
from ..kkapps import KKAppsPlugin
from ..creation import CreationPlugin
from ..evolution import EvolutionPlugin
from ..materials import MaterialsPlugin
from ..kkapps.preview import PreviewPlugin
from ..messaging.inbox import InboxPlugin
from ..messaging.message_processor import MessageProcessorPlugin
from ..messaging.outbox import OutboxPlugin
from ..model.auxiliary import AuxiliaryModelsPlugin
from ..notifications import NotificationsPlugin
from ..scheduler import SchedulerPlugin
from ..sessions.archive import SessionArchivePlugin
from ..sessions.commands import SessionCommandsPlugin
from ..workbench import WorkbenchPlugin
from ..workbench.task_board import TaskBoardPlugin


SERVER_PLUGINS = {
    AuxiliaryModelsPlugin: ('data_dir',),
    KKAppsPlugin: ('apps',),
    CreationPlugin: ('data_dir', 'workspace'),
    MaterialsPlugin: ('data_dir',),
    PreviewPlugin: (),
    ArtifactsPlugin: ('workspace',),
    SchedulerPlugin: ('sessions', 'execute', 'model_factory', 'settings', 'workspace', 'lanes'),
    WorkbenchPlugin: ('workspace', 'resolve_workspace'),
    TaskBoardPlugin: ('workspace',),
    InboxPlugin: ('lanes',),
    SessionCommandsPlugin: ('sessions', 'settings', 'model_factory'),
    OutboxPlugin: ('routed',),
    NotificationsPlugin: ('discussion_updates',),
    ApprovalPlugin: (),
    QuestionBrokerPlugin: (),
    MessageProcessorPlugin: ('execute', 'sessions'),
    SessionArchivePlugin: ('sessions',),
    EvolutionPlugin: ('workspace', 'sessions', 'execute', 'load_model', 'resolve_workspace', 'foreground'),
}
