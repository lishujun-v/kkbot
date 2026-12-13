"""Register the task's memory snapshot and maintenance tool."""
import asyncio

from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT
from .knowledge import MAX_CONTENT, MAX_PAGE_SIZE
from .nodes import create_nodes
from .store import maintain

MEMORY_NODE = "node.memory"
NODE_ID = {'type': 'integer', 'minimum': 1, 'maximum': 2**63 - 1}
IDENTIFIER = {'oneOf': [{'required': ['node_id']}, {'required': ['old_text']}]}


def _operation(target, action, *, required=(), optional=(), identify=False):
    schema = {
        'properties': {'target': {'const': target}, 'action': {'const': action},
                       **dict.fromkeys((*required, *optional), True)},
        'required': list(required),
        'additionalProperties': False,
    }
    if identify:
        schema['properties'].update(node_id=True, old_text=True)
        schema.update(IDENTIFIER)
    return schema


PAGE = ('after', 'limit')
FILTERS = ('category', 'project')
METADATA = (*FILTERS, 'source')
PARAMETERS = {
    'type': 'object',
    'properties': {
        'target': {'enum': ['user', 'knowledge']},
        'action': {'enum': ['list', 'add', 'replace', 'remove', 'search', 'get', 'link', 'unlink', 'neighbors']},
        'content': {'type': 'string', 'minLength': 1, 'maxLength': MAX_CONTENT},
        'old_text': {'type': 'string', 'minLength': 1, 'maxLength': MAX_CONTENT},
        'node_id': NODE_ID,
        'related_id': NODE_ID,
        'relation': {'type': 'string', 'minLength': 1, 'maxLength': 64,
                     'description': 'Directed relation from node_id to related_id.'},
        'category': {'type': 'string', 'minLength': 1, 'maxLength': 64},
        'project': {'type': 'string', 'maxLength': 128},
        'source': {'type': 'string', 'maxLength': 512},
        'query': {'type': 'string', 'minLength': 1, 'maxLength': 240,
                  'description': 'Keywords separated by spaces. All must match the knowledge text.'},
        'after': NODE_ID | {'minimum': 0, 'description': 'Cursor from next_after.'},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': MAX_PAGE_SIZE},
        'offset': NODE_ID | {'minimum': 0, 'description': 'Character offset from next_offset.'},
    },
    'required': ['target', 'action'],
    'additionalProperties': False,
    'oneOf': [
        _operation('user', 'list'),
        _operation('user', 'add', required=('content',)),
        _operation('user', 'replace', required=('content', 'old_text')),
        _operation('user', 'remove', required=('old_text',)),
        _operation('knowledge', 'list', optional=(*FILTERS, *PAGE)),
        _operation('knowledge', 'search', required=('query',), optional=(*FILTERS, *PAGE)),
        _operation('knowledge', 'get', required=('node_id',), optional=('offset',)),
        _operation('knowledge', 'add', required=('content',), optional=METADATA),
        _operation('knowledge', 'replace', required=('content',), optional=METADATA, identify=True),
        _operation('knowledge', 'remove', identify=True),
        _operation('knowledge', 'link', required=('node_id', 'related_id', 'relation')),
        _operation('knowledge', 'unlink', required=('node_id', 'related_id', 'relation')),
        _operation('knowledge', 'neighbors', required=('node_id',), optional=PAGE),
    ],
}


class MemoryPlugin(BuiltinPlugin):
    name = 'memory'
    requires = (ENVIRONMENT, 'tool.registry')
    provides = (MEMORY_NODE,)

    def setup(self, ctx):
        config, model = ctx.get(ENVIRONMENT)
        ctx.provide(MEMORY_NODE, create_nodes(config, model)['load_memory'])
        if config.subagent_depth:
            return

        async def memory(**args):
            if (getattr(config, 'execution_checkpoint', None) and config.task_mode == 'code'
                    and args['action'] not in ('list', 'search', 'get', 'neighbors')):
                return {'error': '代码候选运行仅可读取共享记忆'}
            work = asyncio.create_task(asyncio.to_thread(maintain, config.data_dir / 'memories', **args))
            try:
                return await asyncio.shield(work)
            except asyncio.CancelledError:
                await asyncio.gather(work, return_exceptions=True)
                raise

        ctx.effect(ctx.get('tool.registry').register(
            'memory',
            'Manage durable memory shared across chats. For user profiles use list, add, replace, or remove '
            'with one Markdown bullet per entry and exact old_text for edits. For the knowledge graph, '
            'search by focused keywords, get full content by node_id, and explore one hop with neighbors. '
            'Add facts with category, project, and source as applicable. Use link or unlink for directed '
            'relations between existing nodes.',
            PARAMETERS, memory))


Plugin = MemoryPlugin
