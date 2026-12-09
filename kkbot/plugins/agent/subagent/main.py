"""Run a bounded child agent within its parent's task lifetime."""
import uuid
from dataclasses import replace

from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT, selected_model


class SubagentPlugin(BuiltinPlugin):
    name = 'subagent'
    inject = (ENVIRONMENT, 'tool.registry')

    def setup(self, ctx):
        config, model = ctx.get(ENVIRONMENT)
        if config.subagent_depth >= 1:
            return

        async def run_subagent(task):
            if not task.strip():
                return {'error': 'Task must not be empty'}
            # Import lazily: service composition itself loads this plugin.
            from ..service import run_agent
            child_id = uuid.uuid4().hex
            child_config = replace(config, run_id=child_id, subagent_depth=config.subagent_depth + 1,
                                   inspection=None, emit=None, resume_plan=None)

            def observe(event):
                if config.emit:
                    config.emit({'type': 'subagent_event', 'subagent_id': child_id, 'event': event})

            result = await run_agent(task, selected_model(config, model), child_config, observe=observe)
            return {'id': child_id, 'status': result['status'],
                    'answer': result.get('final_answer'), 'stop_reason': result.get('stop_reason')}

        ctx.effect(ctx.get('tool.registry').register(
            'subagent', 'Run a focused subtask in a separate agent and wait for its result.',
            {'type': 'object', 'properties': {'task': {'type': 'string', 'minLength': 1, 'maxLength': 8192}},
             'required': ['task'], 'additionalProperties': False}, run_subagent))


Plugin = SubagentPlugin
