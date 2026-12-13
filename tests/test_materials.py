import asyncio

from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.agent.context.memory.knowledge import maintain_knowledge
from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore


def test_materials_reads_saved_knowledge_and_can_find_nodes_outside_the_overview(tmp_path):
    paths = initialize(AppPaths(tmp_path / 'home'))
    memory = paths.data / 'memories'
    memory.mkdir()
    (memory / 'USER.md').write_text('Private profile', encoding='utf-8')
    source = maintain_knowledge(memory, 'add', content='Transformer: Architecture',
                                category='concept', project='Research', source='Paper')['node_id']
    for index in range(63):
        maintain_knowledge(memory, 'add', content=f'Note {index}')
    target = maintain_knowledge(memory, 'add', content='Encoder: Transformer component',
                                category='concept', project='Research')['node_id']
    maintain_knowledge(memory, 'link', node_id=source, related_id=target, relation='contains')
    app = create_app(store=SettingsStore(paths.settings), model_factory=None, agent_run=run_agent, paths=paths)
    route = '/api/materials/knowledge'

    async def check():
        async with TestClient(TestServer(app)) as client:
            assert (await client.get(route, headers={'Origin': 'null'})).status == 403
            overview = await (await client.get(route + '/graph')).json()
            assert overview['partial'] and len(overview['entries']) == 60
            assert source not in [node['id'] for node in overview['entries']]
            assert overview['edges'] == []
            match = await (await client.get(route, params={
                'query': 'transformer', 'category': 'concept', 'project': 'Research',
            })).json()
            assert [entry['id'] for entry in match['entries']] == [source, target]
            facets = await (await client.get(route + '/filters')).json()
            assert facets == {'category': ['concept', 'fact'], 'project': ['Research']}
            page = await (await client.get(route)).json()
            assert len(page['entries']) == 24
            second = await (await client.get(route, params={'after': page['next_after']})).json()
            assert second['entries'][0]['id'] > page['entries'][-1]['id']
            detail = await (await client.get(f'{route}/{target}')).json()
            assert detail['node']['id'] == target
            assert [(row['source_id'], row['target_id'], row['relation']) for row in detail['entries']] == [
                (source, target, 'contains'),
            ]
            assert not (await (await client.get(route, params={'query': 'Private profile'})).json())['entries']
            assert (await client.get(f'{route}/99999')).status == 404
            assert (await client.get(route, params={'after': '-1'})).status == 400

    asyncio.run(check())
