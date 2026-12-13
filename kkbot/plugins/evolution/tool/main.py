"""Queue requests from conversations and suggestions from background runs."""
from ...base import BuiltinPlugin
from ...agent.environment import ENVIRONMENT

PARAMETERS = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'action': {'enum': ['enqueue', 'suggest', 'follow_up']},
        'title': {'type': 'string', 'minLength': 1, 'maxLength': 180},
        'prompt': {'type': 'string', 'minLength': 1, 'maxLength': 16000},
        'criteria': {'type': 'string', 'minLength': 1, 'maxLength': 8000},
        'kind': {'enum': ['general', 'code']},
    },
    'required': ['action', 'title', 'prompt', 'criteria'],
}


class EvolutionToolPlugin(BuiltinPlugin):
    name = 'evolution-tool'
    requires = (ENVIRONMENT, 'tool.registry')

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        if getattr(config, 'evolution', None) is None or config.subagent_depth:
            return

        async def queue_task(action, **payload):
            row = await config.evolution.from_agent(config.run_id, action, payload)
            return {key: row[key] for key in ('id', 'title', 'status', 'source')}

        ctx.effect(ctx.get('tool.registry').register(
            'evolution_task',
            'Add a task to the self-improvement queue. Use enqueue only when a foreground user explicitly asks you to '
            'queue the task. Use follow_up for a concrete next step within the current authorized background task. '
            'Set kind=code for changes to KKBot source. Each code direction is analyzed read-only and awaits '
            'user goal selection before implementation. Use suggest for new directions or optional improvements.',
            PARAMETERS, queue_task))
        if config.evolution.can_validate(config.run_id):
            async def validate(steps=None):
                return await config.evolution.validate(config.run_id, steps or [])

            def step(action, *fields):
                properties = {'action': {'const': action},
                              **{key: {'type': 'string', 'minLength': 1, 'maxLength': 1200} for key in fields}}
                return {'type': 'object', 'properties': properties, 'required': list(properties),
                        'additionalProperties': False}

            ctx.effect(ctx.get('tool.registry').register(
                'evolution_validate',
                'Deploy the current candidate inside a clean KKBot trial and verify readiness. Omit steps for an HTTP '
                'smoke check, or use inspect and selector steps for isolated browser checks. Use this instead of '
                'binding ports in the workspace shell or driving a foreground browser.',
                {'type': 'object', 'additionalProperties': False, 'properties': {'steps': {
                    'type': 'array', 'minItems': 1, 'maxItems': 12, 'items': {'oneOf': [
                        step('inspect'), step('click', 'selector'), step('fill', 'selector', 'value'),
                        step('press', 'selector', 'value'), step('expect_visible', 'selector'),
                        step('expect_text', 'selector', 'value'),
                    ]}}}}, validate))


Plugin = EvolutionToolPlugin
