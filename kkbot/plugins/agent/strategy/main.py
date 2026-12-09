"""Select a task execution strategy without changing the ReAct loop."""
from ...base import BuiltinPlugin
from ....contracts import apply_result


class StrategyPlugin(BuiltinPlugin):
    name = 'agent-strategy'
    inject = ('node.loop', 'agent.plan_executor')
    provides = ('node.execution',)

    def setup(self, ctx):
        react, plan = ctx.get('node.loop'), ctx.get('agent.plan_executor')

        async def execute(state):
            if state.get('agent_mode') == 'plan' or state.get('resume_plan'):
                return await plan(state)
            result = await react(state)
            if result.route == 'plan':
                apply_result(state, result)
                return await plan(state)
            return result
        ctx.provide('node.execution', execute)


Plugin = StrategyPlugin
