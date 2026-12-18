"""Task input validation and model selection shared by local transports."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...agent.task_modes import validate_task_mode, DEFAULT_TASK_MODE
from ...model import apply_reasoning_effort, resolve_reasoning_effort
from ...sessions.commands import reject_chat_command
from ...sessions.session import validate_file_references


def validate_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('请求格式无效')
    prompt, history = payload.get('prompt'), payload.get('history', [])
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(history, list) or len(history) > 24:
        raise ValueError('消息格式无效')
    reject_chat_command(prompt)
    for message in history:
        if (not isinstance(message, dict) or set(message) != {'role', 'content'}
                or message['role'] not in ('user', 'assistant') or not isinstance(message['content'], str)):
            raise ValueError('历史消息格式无效')
    return prompt, history


@dataclass
class PreparedRun:
    prompt: str
    history: list
    model: object
    model_id: str | None
    workdir: Path
    references: list
    effort: str | None


@dataclass
class RunRequests:
    store: object
    model_factory: Callable
    workspace: Path
    resolve_workspace: Callable

    def load_model(self, model_id, effort):
        settings = self.store.select(model_id) if model_id is not None else self.store.load()
        if not settings.get('api_key') or not settings.get('model'):
            raise ValueError('请先在设置中配置模型和 API Key')
        effort = resolve_reasoning_effort(settings, effort)
        model = self.model_factory(apply_reasoning_effort(settings, effort))
        if hasattr(model, 'upload_root'):
            model.upload_root = self.workspace / 'uploads'
        return model, settings.get('id', model_id), effort

    def model_choices(self):
        profiles = self.store.profiles()['profiles']
        return [{'id': p['id'], 'name': p['model'], 'provider': p['provider_id']}
                for p in profiles if p['has_api_key'] and p['model']][:100]

    def prepare(self, payload):
        prompt, history = validate_run(payload)
        references = validate_file_references(payload.get('file_references', []))
        model, model_id, effort = self.load_model(payload.get('model_id'), payload.get('reasoning_effort'))
        if payload.get('execution_mode', 'safe') not in ('safe', 'ask', 'auto'):
            raise ValueError('执行模式无效')
        if payload.get('agent_mode', 'react') not in ('react', 'plan'):
            raise ValueError('Agent 模式无效')
        validate_task_mode(payload.get('task_mode', DEFAULT_TASK_MODE))
        return PreparedRun(prompt, history, model, model_id, self.resolve_workspace(payload.get('workdir')),
                           references, effort)
