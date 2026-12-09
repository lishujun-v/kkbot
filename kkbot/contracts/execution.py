"""Shared task execution result contract."""
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Result:
    """Changes produced by a task capability; applied by its caller."""
    set: dict[str, Any] = field(default_factory=dict)
    append: dict[str, list[Any]] = field(default_factory=dict)
    route: str | None = None


def apply_result(state, result):
    if not isinstance(result, Result):
        raise TypeError('Plugin service must return Result')
    if result.set.keys() & result.append.keys():
        raise ValueError('A field cannot be both replaced and appended')
    for key, values in result.append.items():
        if not isinstance(values, list) or not isinstance(state.get(key), list):
            raise TypeError(f'Invalid append to {key}')
    state.update(result.set)
    for key, values in result.append.items():
        state[key] = [*state[key], *values]
