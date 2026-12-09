"""Validate a model-submitted plan and hand it to the task strategy."""
from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT
from ...planner import validate_plan

CREATE_PLAN = 'create_plan'
PLAN_HANDOFF = 'agent.plan_handoff'


class CreatePlanToolPlugin(BuiltinPlugin):
    name = 'create-plan-tool'
    inject = (ENVIRONMENT, 'tool.registry')
    provides = (PLAN_HANDOFF,)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        if config.agent_mode == 'plan' or config.resume_plan:
            ctx.provide(PLAN_HANDOFF, lambda: None)
            return

        registry = ctx.get('tool.registry')
        pending = None

        def take_plan():
            nonlocal pending
            steps, pending = pending, None
            if steps is not None:
                unregister()
            return steps

        async def submit(steps):
            nonlocal pending
            if pending is not None:
                return {'error': 'A plan has already been accepted for this task.'}
            pending = validate_plan({'steps': steps})
            return {'status': 'accepted', 'step_count': len(pending)}

        schema = {
            'type': 'object',
            'properties': {'steps': {
                'type': 'array', 'minItems': 1, 'maxItems': 12,
                'items': {
                    'type': 'object',
                    'properties': {
                        'id': {'type': 'string'},
                        'title': {'type': 'string'},
                        'goal': {'type': 'string'},
                        'depends_on': {'type': 'array', 'items': {'type': 'string'}},
                    },
                    'required': ['id', 'title', 'goal', 'depends_on'],
                    'additionalProperties': False,
                },
            }},
            'required': ['steps'],
            'additionalProperties': False,
        }
        unregister = registry.register(
            CREATE_PLAN,
            'Switch to stepwise execution for a complex task with dependent steps or milestones to verify. '
            'Use direct answers or ordinary tools for simple tasks. Submit only the work that remains, '
            'accounting for verified work already done. Call this tool by itself. '
            'Use the user language for titles and goals, ASCII IDs, and depends_on with prerequisite IDs '
            'from this plan. An accepted plan is executed automatically.',
            schema, submit,
        )
        ctx.effect(unregister)
        ctx.provide(PLAN_HANDOFF, take_plan)


Plugin = CreatePlanToolPlugin
