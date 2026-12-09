"""Plan a single ReAct round by invoking the model and interpreting its reply."""
import asyncio
import time

from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT
from ....contracts import Result, apply_result


class RoundOrchestratorPlugin(BuiltinPlugin):
    name = 'round-orchestrator'
    inject = (ENVIRONMENT, 'node.llm', 'node.route')
    provides = ('agent.round',)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        steps = [(name, ctx.get('node.' + name)) for name in ('llm', 'route')]

        async def plan(state):
            for name, execute in steps:
                event = {'node': name, 'parent': 'loop', 'iteration': state['iteration']}
                started = time.monotonic()
                if config.emit:
                    config.emit({**event, 'status': 'running'})
                status = 'failed'
                try:
                    result = await execute(state)
                    apply_result(state, result)
                    status = 'completed'
                except asyncio.CancelledError:
                    status = 'cancelled'
                    raise
                finally:
                    if config.emit:
                        config.emit({**event, 'status': status, 'duration_ms': round((time.monotonic() - started) * 1000)})
            return Result(route=result.route)

        ctx.provide('agent.round', plan)


Plugin = RoundOrchestratorPlugin
