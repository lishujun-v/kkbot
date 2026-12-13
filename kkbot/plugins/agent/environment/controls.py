"""Runtime selections owned by a single admitted task."""
from dataclasses import dataclass


@dataclass(frozen=True)
class RunOptions:
    model: object
    model_id: str | None
    reasoning_effort: str | None
    execution_mode: str
    task_mode: str = 'general'

    def public(self):
        return {'model_id': self.model_id, 'reasoning_effort': self.reasoning_effort,
                'execution_mode': self.execution_mode, 'task_mode': self.task_mode}


@dataclass
class RunControls:
    options: RunOptions


def selected_model(config, fallback):
    controls = getattr(config, 'controls', None)
    return controls.options.model if controls else fallback


def execution_mode(config):
    controls = getattr(config, 'controls', None)
    return controls.options.execution_mode if controls else getattr(config, 'execution_mode', 'safe')
