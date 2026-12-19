"""Run the real server composition on loopback with an isolated mock model."""
import asyncio
import ipaddress
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from kkbot.plugins.agent.context.memory.knowledge import maintain_knowledge
from kkbot.plugins.connectivity.gateway.main import MobilePeer
from kkbot.plugins.connectivity.transport import TRANSPORT
from kkbot.plugins.connectivity.transport import main as lan
from kkbot.plugins.messaging.run_access import RUN_ACCESS
from kkbot.plugins.server.websocket import create_app
from kkbot.plugins.settings.paths import AppPaths, initialize


# Inject loss at the gateway, keeping TLS and the actual submission store in use.
packets = {}
calls = {}
command = MobilePeer.command


async def unreliable(peer, msg):
    prompt = msg.get('prompt', '')
    if msg['type'] == 'run' and prompt.startswith('loss:'):
        attempts = packets.setdefault(prompt, [])
        attempts.append(msg)
        print(json.dumps(msg), flush=True)
        if prompt == 'loss:ack':
            peer.send = lambda _: None
        elif prompt != 'loss:first' or len(attempts) == 1:
            return
    await command(peer, msg)


async def agent(prompt, model, config, observe, **kwargs):
    if prompt.startswith('loss:'):
        calls[prompt] = calls.get(prompt, 0) + 1
    observe(dict(node='start', sequence=1, status='running'))
    if prompt == 'resume':
        observe(dict(type='plan_status', status='planning'))
        observe(dict(node='llm', sequence=2, status='running'))
        observe(dict(type='model_retry', message='private'))
        observe(dict(type='model_delta', kind='thinking', content='private'))
    observe(dict(type='model_delta', kind='content', content='你好'))
    if prompt.startswith('transfer'):
        path = Path(prompt.split('\n- ')[-1])
        assert path.read_bytes() == b'a' * 65537
        (Path(config.workdir) / '结果.txt').write_bytes(path.read_bytes())
        return dict(status='completed', final_answer='[下载](<结果.txt>)')
    if prompt == 'hello':
        assert model == 'selected' and config.task_mode == 'research'
        assert config.workdir.name == '测试' and config.execution_mode == 'safe'
    if prompt == 'new conversation':
        assert not kwargs['history']
    if prompt in ('auto task', 'auto followup'):
        assert config.execution_mode == 'auto'
        return dict(status='completed', final_answer='自动模式已执行')
    if prompt == 'continue conversation':
        assert kwargs['history'][0]['content'] == 'hello'
        assert all(m['content'] != 'new conversation' for m in kwargs['history'])
    if prompt == 'workflow':
        answer = await config.ask_user(dict(type='multiple_choice', question='选择内容', options=['图', '文']))
        ok = await config.approval('pwd', config.workdir, '确认目录')
        return dict(status='completed', final_answer=''.join(answer) + str(ok))
    if prompt == 'stop':
        await asyncio.Event().wait()
    await asyncio.sleep(.4)
    observe(dict(node='end', sequence=7, status='completed'))
    return dict(status='completed', final_answer='你好，手机')


async def main():
    runtime = []
    with tempfile.TemporaryDirectory() as root:
        paths = initialize(AppPaths(Path(root)/'.kkbot'), legacy_data=Path(root)/'missing')
        maintain_knowledge(paths.data / 'memories', 'add', content='编码器用于特征提取')
        (paths.workspace / '测试').mkdir()
        (paths.workspace / '测试' / '说明.md').write_bytes(b'example')
        store = SimpleNamespace(
            load=lambda: dict(api_key='test', model='mock'),
            profiles=lambda: dict(profiles=[dict(id='selected', model='selected', provider_id='local test',
                                                has_api_key=True)]),
            select=lambda ident: dict(id=ident, api_key='test', model='selected'))
        app = create_app(store=store,
                         model_factory=lambda settings: settings['model'], agent_run=agent, paths=paths,
                         inspection={'attach': lambda _, service, scope: runtime.append(service)})
        async with TestClient(TestServer(app, host='127.0.0.1')):
            sessions = runtime[0].get_service(RUN_ACCESS).sessions
            sessions.start('desktop', 'desktop-run', '电脑发起的任务', 'mock', paths.workspace.as_posix())
            sessions.append_event('desktop-run', dict(type='started'))
            transport = runtime[0].get_service(TRANSPORT)
            await transport.listen('127.0.0.1', 0)
            pairing = transport.pairing
            pairing.invite(transport.host, transport.port, transport.pin)
            print(json.dumps(dict(host=transport.host, port=transport.port, pin=transport.pin,
                                  token=pairing.token)), flush=True)
            while not pairing.offer:
                await asyncio.sleep(.01)
            print(pairing.offer['code'], flush=True)
            if await asyncio.to_thread(sys.stdin.readline) == 'confirm\n':
                key = pairing.offer['id']
                pairing.decide(pairing.offer['ticket'], True, True)
                transport.devices.set_approval(key, True)
                for grant in ('files', 'knowledge', 'directory', 'workspace_read', 'tasks', 'schedules',
                              'run_options', 'workspaces', 'knowledge_import', 'auto_run'):
                    transport.devices.set_permission(key, grant, True)
            if await asyncio.to_thread(sys.stdin.readline) == 'counts\n':
                print(json.dumps(calls), flush=True)


if __name__ == '__main__':
    with patch.object(MobilePeer, 'command', unreliable), patch.object(lan, 'addresses', return_value=['127.0.0.1']), \
         patch.object(lan, 'LAN', (ipaddress.ip_network('127.0.0.0/8'),)):
        asyncio.run(main())
