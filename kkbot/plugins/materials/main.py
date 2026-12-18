"""Local WebUI access to objective knowledge in the memory plugin."""
import asyncio

from aiohttp import web

from ..agent.context.memory.knowledge import (
    knowledge_detail, knowledge_filters, knowledge_overview, maintain_knowledge,
)
from ..base import BuiltinPlugin

MATERIALS = 'web.materials'


class MaterialsPlugin(BuiltinPlugin):
    name = 'materials'
    provides = (MATERIALS,)
    web_routes = (
        ('GET', '/api/materials/knowledge', MATERIALS, 'handle'),
        ('GET', '/api/materials/knowledge/{operation:graph|filters}', MATERIALS, 'handle'),
        ('GET', r'/api/materials/knowledge/{node_id:\d+}', MATERIALS, 'handle'),
    )

    def __init__(self, config, *, data_dir):
        super().__init__(config)
        self.directory = data_dir / 'memories'

    def read(self, operation, params, node_id):
        if operation == 'graph':
            return knowledge_overview(self.directory)
        if operation == 'filters':
            return knowledge_filters(self.directory)
        after = int(params.get('after', '0'))
        if not 0 <= after < 2**63:
            raise ValueError('无效的分页位置')
        if node_id is not None:
            node_id = int(node_id)
            if not 0 < node_id < 2**63:
                raise ValueError('无效的知识编号')
            return knowledge_detail(self.directory, node_id, after=after)
        filters = {key: params.get(key, '').strip() for key in ('query', 'category', 'project')}
        if any(len(value) > 512 or '\0' in value for value in filters.values()):
            raise ValueError('检索条件过长或包含无效字符')
        return maintain_knowledge(self.directory, 'search', after=after, limit=24,
                                  **{key: value or None for key, value in filters.items()})

    def import_note(self, content):
        return maintain_knowledge(self.directory, 'add', content=content,
                                  category='inbox', source='iPhone')

    async def handle(self, request):
        headers = {'Cache-Control': 'no-store'}
        try:
            data = await asyncio.to_thread(self.read, request.match_info.get('operation'),
                                           request.query, request.match_info.get('node_id'))
        except KeyError:
            return web.json_response({'error': '这条知识已不存在。'}, status=404, headers=headers)
        except ValueError:
            return web.json_response({'error': '知识请求参数或数据库版本无效。'}, status=400, headers=headers)
        return web.json_response(data, headers=headers)

    def setup(self, ctx):
        ctx.provide(MATERIALS, self)
