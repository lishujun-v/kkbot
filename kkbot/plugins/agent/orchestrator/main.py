"""Coordinate one agent task using services provided by Cordis plugins."""
import asyncio
import time
from copy import deepcopy
from ....contracts import Result, apply_result

from ...base import BuiltinPlugin


class OrchestratorPlugin(BuiltinPlugin):
    name = 'orchestrator'
    inject = tuple(f'node.{name}' for name in ('start', 'prompt', 'memory', 'skills', 'tools', 'context', 'execution', 'end'))
    provides = ('agent.orchestrator',)

    def setup(self, ctx):
        steps = [(name.removeprefix('node.'), ctx.get(name)) for name in self.inject]

        async def run(initial, observe=None):
            state = deepcopy(initial)
            records = []
            for name, execute in steps:
                record = {'node': 'loop' if name == 'execution' else name, 'sequence': len(records), 'status': 'running'}
                records.append(record)
                if observe:
                    observe(record.copy())
                started = time.monotonic()
                try:
                    remaining = max(0, state['deadline'] - time.monotonic())
                    result = await asyncio.wait_for(execute(state), timeout=remaining)
                    apply_result(state, result)
                    record.update(status='completed', route=result.route)
                except asyncio.TimeoutError:
                    record['status'] = 'cancelled'
                    state.update(status='stopped', stop_reason='timeout')
                    break
                except asyncio.CancelledError:
                    record['status'] = 'cancelled'
                    raise
                except Exception:
                    record['status'] = 'failed'
                    raise
                finally:
                    record['duration_ms'] = round((time.monotonic() - started) * 1000)
                    if observe:
                        observe(record.copy())
            state['node_runs'] = records
            return state

        ctx.provide('agent.orchestrator', run)


Plugin = OrchestratorPlugin
