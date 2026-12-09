"""Create an isolated ReAct loop for each agent task."""
import asyncio
import hashlib
import json
import time

from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT
from ..tools.create_plan import CREATE_PLAN, PLAN_HANDOFF
from ....contracts import Result, apply_result

MAX_UNCHANGED_TOOL_BATCHES = 3


def fingerprint(text):
    try:
        text = json.dumps(json.loads(text), sort_keys=True, separators=(',', ':'))
    except (ValueError, RecursionError):
        pass
    return hashlib.sha256(text.encode('utf-8', errors='surrogatepass')).digest()


def current_turn_messages(messages):
    """Keep the transcript after the current user request, including compacted rounds."""
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].get('role') == 'user':
            return messages[index + 1:]
    return []


class AgentLoop:
    outputs = ('messages', 'iteration', 'last_model_result', 'status', 'stop_reason', 'final_answer')

    def __init__(self, state, config, gate, plan_round, execute_tools, take_plan):
        self.state, self.config = state, config
        self.gate, self.plan_round, self.execute_tools = gate, plan_round, execute_tools
        self.take_plan = take_plan
        self.tool_batches = {}

    async def step(self, name, execute):
        state, config = self.state, self.config
        event = {'node': name, 'parent': 'loop', 'iteration': state['iteration']}
        started = time.monotonic()
        if config.emit:
            config.emit({**event, 'status': 'running'})
        status = 'failed'
        try:
            result = await execute(state)
            apply_result(state, result)
            status = 'completed'
            return result.route
        except asyncio.CancelledError:
            status = 'cancelled'
            raise
        finally:
            if config.emit:
                config.emit({**event, 'status': status, 'duration_ms': round((time.monotonic() - started) * 1000)})

    async def run(self):
        while await self.step('gate', self.gate) == 'continue':
            decision = await self.plan_round(self.state)
            apply_result(self.state, decision)
            if decision.route == 'end':
                break
            state = self.state
            calls = (state.get('last_model_result') or {}).get('tool_calls') or []
            # Providers issue new call IDs each round even for identical work.
            batch = tuple((call['function']['name'], fingerprint(call['function']['arguments']))
                          for call in calls)
            previous, repeats = self.tool_batches.get(batch, (None, 0))
            messages = state['messages']
            if repeats >= MAX_UNCHANGED_TOOL_BATCHES:
                # The proposed calls never ran. Do not pass an unmatched tool
                # call to the next model request or save it to conversation history.
                if messages and messages[-1] is state['last_model_result']:
                    messages.pop()
                state.update(status='stopped', stop_reason='repeated_tool_batch')
                if self.config.emit:
                    self.config.emit({'type': 'tool_loop_detected', 'iteration': state['iteration'],
                                      'repeats': repeats, 'tools': list(dict.fromkeys(name for name, _ in batch))})
                break
            start = len(messages)
            # Keep the existing flow event name for WebUI and stored traces.
            await self.step('bash', self.execute_tools)
            if batch:
                results = {m.get('tool_call_id'): m.get('content') for m in state['messages'][start:]
                           if m.get('role') == 'tool'}
                if all(isinstance(results.get(call['id']), str) for call in calls):
                    outcome = tuple(fingerprint(results[call['id']]) for call in calls)
                    self.tool_batches[batch] = (outcome, repeats + 1 if previous == outcome else 1)
                else:
                    self.tool_batches.pop(batch, None)
            # Persist only complete tool-call/result groups, so they can be
            # passed back to any provider if this task is later interrupted.
            if self.config.emit:
                checkpoint = {'type': 'round_checkpoint', 'iteration': self.state['iteration']}
                if step_id := self.state.get('plan_step_id'):
                    checkpoint.update(step_id=step_id, messages=current_turn_messages(self.state['messages']))
                else:
                    checkpoint['messages'] = [m for m in self.state['messages'] if m.get('role') != 'system']
                self.config.emit(checkpoint)
            if steps := self.take_plan():
                tools = [tool for tool in state['tools'] if tool['function']['name'] != CREATE_PLAN]
                return Result(set={'submitted_plan': steps, 'tools': tools}, route='plan')
        return Result(set={key: self.state[key] for key in self.outputs if key in self.state})


class LoopPlugin(BuiltinPlugin):
    name = 'loop'
    inject = (ENVIRONMENT, 'node.gate', 'agent.round', 'node.tool_execution', PLAN_HANDOFF)
    provides = ('node.loop',)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        gate, plan, tools = (ctx.get(name) for name in ('node.gate', 'agent.round', 'node.tool_execution'))
        take_plan = ctx.get(PLAN_HANDOFF)

        async def run(state):
            return await AgentLoop(state, config, gate, plan, tools, take_plan).run()

        ctx.provide('node.loop', run)


Plugin = LoopPlugin
