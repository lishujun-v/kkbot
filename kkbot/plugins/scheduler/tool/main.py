"""Expose the server scheduler to an agent task through the tool registry."""
import time
from ...base import BuiltinPlugin
from ...agent.environment import ENVIRONMENT


class ScheduleToolPlugin(BuiltinPlugin):
    name = 'schedule-tool'
    inject = (ENVIRONMENT, 'tool.registry')

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        scheduler = config.scheduler
        if scheduler is None or config.subagent_depth:
            return

        async def schedule(action, prompt=None, delay_seconds=None, interval_seconds=None, schedule_id=None):
            if action == 'list':
                return {'schedules': scheduler.list()}
            if action == 'delete':
                if not schedule_id:
                    return {'error': 'schedule_id is required'}
                try:
                    scheduler.delete(schedule_id)
                except KeyError:
                    return {'error': 'Schedule not found'}
                return {'deleted': schedule_id}
            if not prompt or delay_seconds is None:
                return {'error': 'prompt and delay_seconds are required'}
            try:
                return scheduler.create({'prompt': prompt, 'next_at': time.time() + delay_seconds,
                                         'interval_seconds': interval_seconds})
            except ValueError as exc:
                return {'error': str(exc)}

        schema = {'type': 'object', 'properties': {
            'action': {'enum': ['create', 'list', 'delete']},
            'prompt': {'type': 'string', 'minLength': 1, 'maxLength': 8192},
            'delay_seconds': {'type': 'number', 'minimum': 0, 'maximum': 31536000},
            'interval_seconds': {'type': 'number', 'minimum': 60, 'maximum': 31536000},
            'schedule_id': {'type': 'string'}}, 'required': ['action'], 'additionalProperties': False}
        ctx.effect(ctx.get('tool.registry').register('schedule_task',
            'Create, list, or delete persistent scheduled tasks. Results are saved in the task session.', schema, schedule))


Plugin = ScheduleToolPlugin
