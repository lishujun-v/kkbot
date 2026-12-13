"""Agent composition and per-task lifecycle."""
from __future__ import annotations

import time
import asyncio
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Protocol

from ..observability.logging import get_logger
from ...cordis import Runtime
from .composition import task_plugin_classes
from .environment import RunControls
from .task_modes import DEFAULT_TASK_MODE, validate_task_mode
from ..loader import create_plugins, mount_plugins
from ..settings.paths import AppPaths, initialize

log = get_logger(__name__)
DEFAULT_MAX_ITERATIONS = 1000


class Model(Protocol):
    async def complete(self, messages: list[dict], tools: list[dict]) -> dict: ...


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: AppPaths.default().data)
    max_iterations: int = DEFAULT_MAX_ITERATIONS
    timeout_seconds: float = 3 * 60 * 60
    bash_timeout: float = 60
    tool_timeout_seconds: float = 180
    context_max_bytes: int = 120000
    context_tool_max_bytes: int = 16000
    workdir: Path = field(default_factory=lambda: AppPaths.default().workspace)
    trace_dir: Path | None = None
    allowed_commands: tuple[str, ...] | None = None
    emit: Any = field(default=None, repr=False, compare=False)
    run_id: str | None = None
    web_shell: bool = False
    inspection: Any = field(default=None, repr=False, compare=False)
    subagent_depth: int = 0
    scheduler: Any = field(default=None, repr=False, compare=False)
    evolution: Any = field(default=None, repr=False, compare=False)
    execution_checkpoint: Callable | None = field(default=None, repr=False, compare=False)
    agent_mode: str = 'react'
    resume_plan: Any = field(default=None, repr=False, compare=False)
    execution_mode: str = 'safe'
    approval: Any = field(default=None, repr=False, compare=False)
    ask_user: Any = field(default=None, repr=False, compare=False)
    controls: RunControls | None = field(default=None, repr=False, compare=False)
    task_mode: str = DEFAULT_TASK_MODE
    resume_workflow: Any = field(default=None, repr=False, compare=False)
    apps_directory: Path | None = None
    browser_preview: Callable | None = None
    trace_enabled: bool = True
    allowed_tools: tuple[str, ...] | None = None


async def run_agent(user_input: str, model: Model, config: Config | None = None, *,
                    observe=None, history=None, plugins=None, plugin_configs=None) -> dict[str, Any]:
    """Run one isolated task; plugins may replace the default capability set."""
    if config is None:
        initialize()
        config = Config()
    if config.agent_mode not in ('react', 'plan'):
        raise ValueError('Agent 模式无效')
    validate_task_mode(config.task_mode)
    config = replace(config, emit=None)
    runtime = Runtime()
    initial = {'run_id': config.run_id or str(uuid.uuid4()), 'history': history or [], 'user_input': user_input,
               'status': 'running', 'iteration': 0, 'stop_reason': None, 'agent_mode': config.agent_mode, 'resume_plan': config.resume_plan,
               'deadline': time.monotonic() + config.timeout_seconds, 'cancelled': False}
    trace = None
    detach = config.inspection['attach'](initial['run_id'], runtime) if config.inspection else None
    try:
        environment_cls, *capabilities, trace_cls = task_plugin_classes(plugins)
        environment = environment_cls({}, agent_config=config, model=model)
        instances = [environment, *create_plugins(capabilities, plugin_configs), trace_cls({})]
        await mount_plugins(runtime, instances)
        trace = runtime.get_service('trace')(initial['run_id'])
        trace.record({'type': 'session_start', 'run_id': initial['run_id'], 'prompt': user_input,
                      'history': history or [], 'task_mode': config.task_mode})
        def emit(event):
            trace.record(event)
            if event.get('type') == 'model_exchange':
                return
            if event.get('node'):
                log.info('run={} node={} status={} duration_ms={}', initial['run_id'], event['node'], event.get('status'), event.get('duration_ms', '-'))
            elif event.get('type') in ('tool_start', 'tool_result'):
                log.info('run={} event={} tool={}', initial['run_id'], event['type'], event.get('tool'))
            if observe:
                observe(event)
        config.emit = emit
        log.info('run={} started', initial['run_id'])
        result = await runtime.get_service('agent.orchestrator')(initial, emit)
        trace.record({'type': 'session_end', 'status': result.get('status'), 'response': result.get('final_answer'), 'error': result.get('stop_reason')})
        log.info('run={} ended status={} reason={}', initial['run_id'], result.get('status'), result.get('stop_reason', '-'))
        return result
    except asyncio.CancelledError:
        if trace:
            trace.record({'type': 'session_end', 'status': 'cancelled'})
        log.info('run={} cancelled', initial['run_id'])
        raise
    except Exception:
        if trace:
            trace.record({'type': 'session_end', 'status': 'failed', 'error': '任务执行异常，详见服务端日志'})
        log.exception('run={} failed', initial['run_id'])
        raise
    finally:
        if trace:
            trace.close()
        try:
            await runtime.close()
        finally:
            if detach:
                detach()
