"""In-process public Agent SDK, backed by the installed Agent service."""
import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from jsonschema import Draft202012Validator

from ...agent.service import Config
from ...agent.tools.ask_user.main import validate_answer
from ...base import BuiltinPlugin
from .task import AccessStop, task_plugins

SDK = 'agent.sdk'
CAPABILITIES = ('read_file', 'write_file')
REQUEST = Draft202012Validator({
    'type': 'object', 'additionalProperties': False, 'required': ['prompt'],
    'properties': {
        'prompt': {'type': 'string', 'minLength': 1, 'maxLength': 32000},
        'context': {'type': 'string', 'maxLength': 32000},
        'capabilities': {'type': 'array', 'items': {'enum': list(CAPABILITIES)}, 'uniqueItems': True},
        'approval_mode': {'enum': ['interactive', 'preauthorized_only']},
        'allow_questions': {'type': 'boolean'},
    },
})


def validate_request(request):
    error = next(REQUEST.iter_errors(request), None)
    if error:
        field = '.'.join(map(str, error.path)) or 'request'
        raise ValueError(f'Invalid Agent request field: {field}')
    if not request['prompt'].strip():
        raise ValueError('prompt must contain text')


@dataclass
class AccessConfig(Config):
    confirm: Optional[Callable] = None


class AgentSDK:
    def __init__(self, agent, default_model):
        self.agent, self.default_model = agent, default_model
        self._active = set()
        self._closed = False

    async def close(self):
        self._closed = True
        tasks = tuple(self._active)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def run(self, request, *, workspace=None, approve=None, ask=None, observe=None, model=None):
        if self._closed:
            raise RuntimeError('Agent SDK is closed')
        validate_request(request)
        tools = list(request.get('capabilities', ()))
        if tools and (workspace is None or not Path(workspace).is_dir()):
            raise ValueError('File capabilities require an existing host workspace')
        interactive = request.get('approval_mode') == 'interactive'
        questions = request.get('allow_questions', False)
        if (interactive and not callable(approve)) or (questions and not callable(ask)):
            raise ValueError('Requested interaction needs a host callback')

        async def question(payload):
            value = await ask(payload)
            if not validate_answer(payload, value):
                raise ValueError('Invalid answer')
            return value

        if questions:
            tools.append('ask_user')
        config = AccessConfig(allowed_tools=tuple(tools), confirm=approve if interactive else None,
                              ask_user=question if questions else None, trace_enabled=False,
                              timeout_seconds=180, max_iterations=16)
        if workspace is not None:
            config.workdir = Path(workspace).resolve(strict=True)
        prompt = request['prompt']
        if request.get('context'):
            prompt = json.dumps({'question': prompt, 'context': request['context']}, ensure_ascii=False)

        def emit(event):
            if observe and event.get('type') == 'model_delta' and event.get('kind') == 'content':
                observe({'type': 'delta', 'content': event['content']})
            elif observe and event.get('type') == 'model_retry':
                observe({'type': 'reset'})

        selected_model = self.default_model() if model is None else model
        task = asyncio.create_task(self.agent(prompt, selected_model, config,
                                              plugins=task_plugins(tools), observe=emit))
        self._active.add(task)
        try:
            result = await task
        except AccessStop as stop:
            return {'status': 'stopped', 'reason': stop.reason, 'tool': stop.tool}
        finally:
            self._active.discard(task)
        reason = result.get('stop_reason')
        if result['status'] == 'failed':
            reason = 'agent_failed'
        return {'status': result['status'], 'answer': result.get('final_answer'), 'reason': reason}


class AgentSDKPlugin(BuiltinPlugin):
    name = 'agent-sdk'
    requires = ('agent', 'settings', 'model')
    provides = (SDK,)

    def setup(self, ctx):
        store, factory = ctx.get('settings'), ctx.get('model')
        service = AgentSDK(ctx.get('agent'), lambda: factory(store.load()))
        ctx.provide(SDK, service)
        ctx.effect(service.close)


@asynccontextmanager
async def open_sdk():
    from ....cordis import Runtime
    from ...agent import AgentPlugin
    from ...loader import mount_plugins
    from ...model.main import ModelServicePlugin
    from ...settings.main import SettingsPlugin

    runtime = Runtime()
    try:
        await mount_plugins(runtime, [SettingsPlugin({}), ModelServicePlugin({}),
                                      AgentPlugin({}), AgentSDKPlugin({})])
        yield runtime.get_service(SDK)
    finally:
        await runtime.close()
