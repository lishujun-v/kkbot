"""Cordis entry point for the shared run service."""
from ...base import BuiltinPlugin
from ...creation import CREATION
from .connection import RunConnection
from .context import PageContext
from .requests import RunRequests

RUN_ACCESS = 'message.run_access'


class RunAccess:
    def __init__(self, requests, sessions, processor, bus, approval, questions, creation, workbench):
        self.prepare = requests.prepare
        self.model_choices = requests.model_choices
        self.load_model = requests.load_model
        self.resolve_workspace = requests.resolve_workspace
        self.sessions = sessions
        self.processor = processor
        self.bus = bus
        self.approval = approval
        self.questions = questions
        self.creation = creation
        self.workbench = workbench
        self.connections = set()

    def connect(self, publish, *, allow_context=False, preview=None):
        """Adapters authenticate and authorize before forwarding commands."""
        context = PageContext(self.creation, self.workbench, self.resolve_workspace, allow_context)
        connection = RunConnection(self, publish, context, preview)
        self.connections.add(connection)
        return connection

    def close(self):
        for connection in tuple(self.connections):
            connection.close()


class RunAccessPlugin(BuiltinPlugin):
    name = 'run-access'
    requires = ('message.processor', 'message.outbox', 'approval.broker', 'question.broker',
                CREATION, 'web.workbench')
    provides = (RUN_ACCESS,)

    def __init__(self, config, *, settings, model_factory, workspace, resolve_workspace, sessions):
        super().__init__(config)
        self.requests = RunRequests(settings, model_factory, workspace, resolve_workspace)
        self.sessions = sessions

    def setup(self, ctx):
        service = RunAccess(self.requests, self.sessions, ctx.get('message.processor'),
                            ctx.get('message.outbox'), ctx.get('approval.broker'),
                            ctx.get('question.broker'), ctx.get(CREATION), ctx.get('web.workbench'))
        ctx.provide(RUN_ACCESS, service)
        ctx.effect(service.close)


Plugin = RunAccessPlugin
