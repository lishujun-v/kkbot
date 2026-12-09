"""Provide the guidance for the task mode selected at submission."""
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


class TaskModesPlugin(BuiltinPlugin):
    name = 'task-modes'
    requires = (ENVIRONMENT,)
    provides = (TASK_MODE_GUIDANCE,)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        mode = validate_task_mode(config.task_mode)
        guidance = '' if mode == DEFAULT_TASK_MODE else files(__package__).joinpath(f'{mode}.md').read_text(encoding='utf-8').strip()
        ctx.provide(TASK_MODE_GUIDANCE, guidance)


Plugin = TaskModesPlugin
