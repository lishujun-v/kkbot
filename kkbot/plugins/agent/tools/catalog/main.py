from ....base import BuiltinPlugin


class CatalogPlugin(BuiltinPlugin):
    name = 'tool-catalog'
    inject = ('tool.registry',)

    def setup(self, ctx):
        registry = ctx.get('tool.registry')

        async def list_tools():
            return {'tools': [item['function'] for item in registry.definitions()]}

        unregister = registry.register('list_tools', 'List the tools available for this task and their parameters.',
                          {'type': 'object', 'properties': {}, 'additionalProperties': False}, list_tools, parallel_safe=True)
        ctx.effect(unregister)
