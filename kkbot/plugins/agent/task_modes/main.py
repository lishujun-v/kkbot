"""Provide the guidance for the task mode selected for each model request."""
from functools import lru_cache
from importlib.resources import files

from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT

DEFAULT_TASK_MODE = 'general'
TASK_MODE_GUIDANCE = 'agent.task_mode_guidance'
TASK_MODES = (DEFAULT_TASK_MODE, 'research', 'code')


def validate_task_mode(value):
    if value not in TASK_MODES:
        raise ValueError('任务模式无效')
    return value


def current_task_mode(config):
    controls = getattr(config, 'controls', None)
    return controls.options.task_mode if controls else config.task_mode


@lru_cache(maxsize=len(TASK_MODES))
def guidance_for(mode):
    validate_task_mode(mode)
    return '' if mode == DEFAULT_TASK_MODE else files(__package__).joinpath(f'{mode}.md').read_text(encoding='utf-8').strip()


class TaskModesPlugin(BuiltinPlugin):
    name = 'task-modes'
    requires = (ENVIRONMENT,)
    provides = (TASK_MODE_GUIDANCE,)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        if not config.controls:
            ctx.provide(TASK_MODE_GUIDANCE, guidance_for(config.task_mode))
            return

        # Project mode-specific instructions onto each request, never into persisted history.
        ctx.provide(TASK_MODE_GUIDANCE, '')

        async def project(messages):
            if not messages or messages[0].get('role') != 'system':
                return
            mode = current_task_mode(config)
            additions = [guidance_for(mode), *await ctx.serial('task_mode.guidance', mode)]
            system = messages[0]
            messages[0] = {**system, 'content': '\n\n'.join(filter(None, [system['content'], *additions]))}

        ctx.on('context.project', project)


Plugin = TaskModesPlugin
