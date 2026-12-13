import asyncio
import json
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer
import pytest

from kkbot.plugins.agent.service import run_agent
from kkbot.plugins.agent_access.sdk import AgentSDK
from kkbot.plugins.agent_access.server.main import create_app


class WriteModel:
    def __init__(self):
        self.tool_sets = []

    async def complete(self, messages, tools):
        self.tool_sets.append([tool['function']['name'] for tool in tools])
        if messages[-1]['role'] == 'tool':
            assert json.loads(messages[-1]['content'])['bytes_written'] == 2
            return {'role': 'assistant', 'content': 'done'}
        return {'role': 'assistant', 'tool_calls': [
            {'type': 'function', 'id': 'create', 'function': {
                'name': 'write_file', 'arguments': '{"path":"report.txt","content":"ok"}'}}]}


def test_sdk_tool_boundary(tmp_path):
    async def check():
        model = WriteModel()
        sdk = AgentSDK(run_agent, lambda: model)
        request = {'prompt': 'write', 'capabilities': ['write_file']}
        denied = await sdk.run({'prompt': 'hello'})
        assert denied['reason'] == 'permission_denied' and model.tool_sets == [[]]
        with pytest.raises(ValueError, match='callback'):
            await sdk.run(dict(request, approval_mode='interactive'), workspace=tmp_path)
        approval = AsyncMock(return_value=False)
        denied = await sdk.run(dict(request, approval_mode='interactive'), workspace=tmp_path, approve=approval)
        assert approval.await_count == 1 and denied['reason'] == 'permission_denied'
        assert not list(tmp_path.iterdir())
        result = await sdk.run(request, workspace=tmp_path)
        assert result['answer'] == 'done' and model.tool_sets[-1] == ['write_file']
        assert (tmp_path / 'report.txt').read_text() == 'ok'
    asyncio.run(check())


def test_server_transports(tmp_path):
    async def check():
        sdk = AgentSDK(run_agent, WriteModel)
        app = create_app(sdk, {'capabilities': ['write_file'], 'workspace': str(tmp_path)}, 'test')
        headers = {'Authorization': 'Bearer test'}
        request = {'prompt': 'write', 'capabilities': ['write_file']}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post('/v1/runs', json=request)).status == 401
            resp = await client.post('/v1/runs', json=dict(request, capabilities=['read_file']), headers=headers)
            assert resp.status == 403
            resp = await client.post('/v1/runs', json={'prompt': 'write'}, headers=headers)
            assert (await resp.json())['reason'] == 'permission_denied'
            for cancel in (True, False):
                async with client.ws_connect('/v1/runs/ws', headers=headers) as ws:
                    await ws.send_json(dict(request, approval_mode='interactive'))
                    question = await ws.receive_json()
                    assert question['type'] == 'approval' and question['tool'] == 'write_file'
                    if cancel:
                        await ws.send_json({'type': 'cancel'})
                        assert (await ws.receive_json())['status'] == 'cancelled'
                        assert not (tmp_path / 'report.txt').exists()
                    else:
                        await ws.send_json({'type': 'reply', 'id': question['id'], 'value': True})
                        result = await ws.receive_json()
                        assert result['type'] == 'result' and result['answer'] == 'done'
            assert (tmp_path / 'report.txt').read_text() == 'ok'
    asyncio.run(check())


def test_standalone_sdk_context_questions_and_shutdown():
    from kkbot.plugins.agent_access.sdk import open_sdk

    class Model:
        async def stream(self, messages, tools, emit):
            if messages[-1]['role'] == 'tool':
                assert json.loads(messages[-1]['content']) == {'answer': 'A'}
                emit('content', 'ok')
                return {'role': 'assistant', 'content': 'ok'}
            assert json.loads(messages[-1]['content'])['context'] == 'chapter'
            assert [tool['function']['name'] for tool in tools] == ['ask_user']
            return {'role': 'assistant', 'tool_calls': [
                {'type': 'function', 'id': 'q', 'function': {'name': 'ask_user',
                 'arguments': '{"question":"Which chapter?","type":"text"}'}}]}

    async def check():
        events = []
        async with open_sdk() as sdk:
            result = await sdk.run({'prompt': 'edit', 'context': 'chapter', 'allow_questions': True},
                                   model=Model(), ask=AsyncMock(return_value='A'), observe=events.append)
            assert result['answer'] == 'ok' and events == [{'type': 'delta', 'content': 'ok'}]
        with pytest.raises(RuntimeError, match='closed'):
            await sdk.run({'prompt': 'hello'}, model=Model())
    asyncio.run(check())
