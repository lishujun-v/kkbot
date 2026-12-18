"""Plugins mounted in the Web Server's Cordis runtime and their init arguments."""
from ..agent.tools.ask_user import QuestionBrokerPlugin
from ..approval import ApprovalPlugin
from ..artifacts import ArtifactsPlugin
from ..kkapps import KKAppsPlugin
from ..connectivity.catalog import CatalogPlugin
from ..connectivity.devices import DevicesPlugin
from ..connectivity.push import PushPlugin
from ..connectivity.gateway import GatewayPlugin
from ..connectivity.pairing import PairingPlugin
from ..connectivity.signaling import SignalingPlugin
from ..connectivity.webrtc import WebRTCPlugin
from ..connectivity.transport import TransportPlugin
from ..creation import CreationPlugin
from ..materials import MaterialsPlugin
from ..kkapps.preview import PreviewPlugin
from ..messaging.inbox import InboxPlugin
from ..messaging.run_access import RunAccessPlugin
from ..messaging.message_processor import MessageProcessorPlugin
from ..messaging.outbox import OutboxPlugin
from ..model.auxiliary import AuxiliaryModelsPlugin
from ..notifications import NotificationsPlugin
from ..scheduler import SchedulerPlugin
from ..sessions.archive import SessionArchivePlugin
from ..sessions.commands import SessionCommandsPlugin
from ..workbench import WorkbenchPlugin
from ..workbench.task_board import TaskBoardPlugin


MODEL_PLUGINS = {AuxiliaryModelsPlugin: ('data_dir',)}
PROJECT_PLUGINS = {
    KKAppsPlugin: ('apps',),
    CreationPlugin: ('data_dir', 'workspace'),
    MaterialsPlugin: ('data_dir',),
    PreviewPlugin: (),
}
AUTOMATION_PLUGINS = {
    SchedulerPlugin: ('sessions', 'execute', 'model_factory', 'settings', 'workspace', 'lanes'),
}
WORKSPACE_PLUGINS = {
    ArtifactsPlugin: ('workspace',),
    WorkbenchPlugin: ('workspace', 'resolve_workspace'),
    TaskBoardPlugin: ('workspace',),
}
MESSAGING_PLUGINS = {
    InboxPlugin: ('lanes',),
    SessionCommandsPlugin: ('sessions', 'settings', 'model_factory'),
    OutboxPlugin: ('routed',),
    NotificationsPlugin: ('discussion_updates',),
    ApprovalPlugin: (),
    QuestionBrokerPlugin: (),
    MessageProcessorPlugin: ('execute', 'sessions'),
    RunAccessPlugin: ('settings', 'model_factory', 'workspace', 'resolve_workspace', 'sessions'),
    SessionArchivePlugin: ('sessions',),
}

CONNECTIVITY_PLUGINS = {
    DevicesPlugin: ('data_dir',),
    PairingPlugin: (),
    CatalogPlugin: ('workspace', 'sessions'),
    PushPlugin: (),
    GatewayPlugin: (),
    SignalingPlugin: ('data_dir',),
    WebRTCPlugin: (),
    TransportPlugin: (),
}

SERVER_PLUGINS = MODEL_PLUGINS | PROJECT_PLUGINS | AUTOMATION_PLUGINS | WORKSPACE_PLUGINS | MESSAGING_PLUGINS | CONNECTIVITY_PLUGINS


def register_feature_routes(router, runtime, plugins):
    """Route declarations belong to their providers. Resolve only after Cordis startup."""
    def endpoint(service, action):
        async def dispatch(request):
            return await getattr(runtime.get_service(service), action)(request)
        return dispatch

    for plugin in plugins:
        for method, path, service, action in getattr(plugin, 'web_routes', ()):
            if service not in plugin.provides:
                raise ValueError(f'{plugin.name} cannot expose {service}')
            handler = endpoint(service, action)
            if method == 'GET' and getattr(plugin, 'allow_head', True):
                router.add_get(path, handler)
            else:
                router.add_route(method, path, handler)
