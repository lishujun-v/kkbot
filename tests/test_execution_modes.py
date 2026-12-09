import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.plugins.agent.service import Config
from kkbot.plugins.approval import ApprovalBroker
from kkbot.plugins.tools.bash.main import register_bash
from kkbot.plugins.tools.registry import ToolRegistry
from tests.server_helpers import running_app


class ExecutionModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_approval_is_one_shot_and_bound_to_run(self):
        broker = ApprovalBroker()
        events = []
        task = asyncio.create_task(broker.request('run-a', events.append, 'pwd', '/tmp', '需要访问'))
        await asyncio.sleep(0)
        request = events[0]
        self.assertFalse(broker.decide('run-b', request['request_id'], True))
        self.assertFalse(task.done())
        self.assertTrue(broker.decide('run-a', request['request_id'], True))
        self.assertTrue(await task)
        self.assertFalse(broker.decide('run-a', request['request_id'], True))

    async def test_safe_mode_never_executes_escalation(self):
        with tempfile.TemporaryDirectory() as root:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root), web_shell=True))
            with patch('asyncio.create_subprocess_exec') as spawn:
                result = await registry.invoke('bash', json.dumps({'command':'pwd', 'sandbox_permissions':'full_access'}))
                self.assertIn('安全模式', result['error'])
                spawn.assert_not_called()

    async def test_ask_mode_needs_approval_and_rejection_does_not_execute(self):
        with tempfile.TemporaryDirectory() as root:
            calls = []

            async def approval(details, cwd, reason):
                calls.append((details, cwd, reason))
                return False

            config = Config(workdir=Path(root), web_shell=True, execution_mode='ask', approval=approval)
            registry = ToolRegistry(config)
            register_bash(registry, config)
            with patch('asyncio.create_subprocess_exec') as spawn:
                result = await registry.invoke('bash', json.dumps({'command': 'pwd'}))
                self.assertIn('未授权', result['error'])
                spawn.assert_not_called()
            self.assertIn('"command": "pwd"', calls[0][0])

    async def test_approved_bash_runs_once_without_sandbox(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            calls = []

            async def approval(details, cwd, reason):
                calls.append(details)
                self.assertFalse((Path(outside) / 'ran.txt').exists())
                return True

            config = Config(workdir=Path(root), web_shell=True, execution_mode='ask', approval=approval)
            registry = ToolRegistry(config)
            register_bash(registry, config)
            command = {'command': 'printf x >> ran.txt', 'working_dir': outside}
            result = await registry.invoke('bash', json.dumps(command))
            self.assertEqual(result['exit_code'], 0, result)
            self.assertEqual((Path(outside) / 'ran.txt').read_text(), 'x')
            self.assertEqual(len(calls), 1)
            self.assertIn(outside, calls[0])

    async def test_auto_mode_runs_without_sandbox(self):
        with tempfile.TemporaryDirectory() as root:
            config = Config(workdir=Path(root), web_shell=True, execution_mode='auto', allowed_commands=())
            registry = ToolRegistry(config)
            register_bash(registry, config)
            result = await registry.invoke('bash', json.dumps({'command':'printf ok', 'working_dir':'/tmp'}))
            self.assertEqual(result['stdout'], 'ok')
            self.assertEqual(result['exit_code'], 0)

    async def test_each_parallel_tool_requires_its_own_decision(self):
        from kkbot.plugins.agent.tools.registry import create_dispatch

        broker, requests, executed = ApprovalBroker(), asyncio.Queue(), []
        config = Config(web_shell=True, execution_mode='ask', tool_timeout_seconds=0.03)
        config.approval = lambda *args: broker.request('run', requests.put_nowait, *args)
        registry = ToolRegistry(config)

        async def read_file(path):
            executed.append(path)
            return {'path': path}

        registry.register('read_file', 'Read file', {'type': 'object'}, read_file, parallel_safe=True)
        calls = [{'id': path, 'function': {'name': 'read_file', 'arguments': json.dumps({'path': path})}}
                 for path in ('first', 'second')]
        run = asyncio.create_task(create_dispatch(config, registry)({'last_model_result': {'tool_calls': calls}}))
        by_path = {}
        for _ in calls:
            event = await asyncio.wait_for(requests.get(), 1)
            tool, args = event['command'].split('\n', 1)
            self.assertEqual(tool, 'read_file')
            by_path[json.loads(args)['path']] = event['request_id']
        await asyncio.sleep(config.tool_timeout_seconds * 2)
        self.assertEqual(executed, [])
        self.assertTrue(broker.decide('run', by_path['first'], False))
        self.assertTrue(broker.decide('run', by_path['second'], True))
        messages = (await asyncio.wait_for(run, 1)).append['messages']
        self.assertEqual(executed, ['second'])
        self.assertTrue(json.loads(messages[0]['content'])['permission_denied'])
        self.assertEqual(json.loads(messages[1]['content']), {'path': 'second'})

    async def test_switching_to_automatic_releases_waiting_tool(self):
        broker, events = ApprovalBroker(), asyncio.Queue()
        config = Config(web_shell=True, execution_mode='ask')
        config.approval = lambda *args: broker.request('run', events.put_nowait, *args)
        registry = ToolRegistry(config)

        async def search():
            return {'searched': True}

        registry.register('search', 'Search', {'type': 'object'}, search)
        waiting = asyncio.create_task(registry.invoke('search', '{}'))
        self.assertEqual((await asyncio.wait_for(events.get(), 1))['type'], 'approval_request')
        config.execution_mode = 'auto'
        broker.resolve_pending('run', automatic=True)
        self.assertEqual(await asyncio.wait_for(waiting, 1), {'searched': True})
        self.assertEqual((await events.get())['reason'], 'automatic_mode')
        self.assertEqual(await registry.invoke('search', '{}'), {'searched': True})
        self.assertTrue(events.empty())

    async def test_safe_mode_fails_closed_without_sandbox(self):
        with tempfile.TemporaryDirectory() as root:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root), web_shell=True))
            with patch('pathlib.Path.is_file', return_value=False), patch('asyncio.create_subprocess_exec') as spawn:
                result = await registry.invoke('bash', json.dumps({'command':'pwd'}))
                self.assertIn('沙箱不可用', result['error'])
                spawn.assert_not_called()

    async def test_websocket_approval_round_trip(self):
        from types import SimpleNamespace
        from aiohttp import WSMsgType
        from tests.model_helpers import configure_model
        from kkbot.plugins.agent.service import run_agent
        from kkbot.plugins.server.websocket import create_app
        from kkbot.plugins.settings.paths import AppPaths, initialize
        from kkbot.plugins.settings.store import SettingsStore

        class Model:
            def __init__(self): self.calls = 0
            async def complete(self, messages, tools):
                self.calls += 1
                if self.calls == 1:
                    return {'role': 'assistant', 'content': None, 'tool_calls': [{'id':'a', 'type':'function', 'function': {'name':'bash', 'arguments':json.dumps({'command':'printf approved'})}}]}
                return {'role':'assistant', 'content':'done'}

        class Socket:
            def __init__(self): self.queue = asyncio.Queue(); self.events = []
            async def prepare(self, request):
                await self.queue.put({'type':'run', 'run_id':'test', 'prompt':'hi', 'execution_mode':'ask'})
            def __aiter__(self): return self
            async def __anext__(self):
                item = await asyncio.wait_for(self.queue.get(), 5)
                if item is None: raise StopAsyncIteration
                return SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(item))
            async def send_json(self, event):
                self.events.append(event)
                if event.get('type') == 'approval_request':
                    await self.queue.put({'type':'approval_decision', 'run_id':'test', 'request_id':event['request_id'], 'approved':True})
                if event.get('type') in ('response', 'error'):
                    await self.queue.put(None)

        with tempfile.TemporaryDirectory() as root:
            paths = initialize(AppPaths(Path(root) / '.kkbot'), legacy_data=Path(root) / 'missing')
            settings = SettingsStore(paths.settings)
            configure_model(settings, {'provider':'openai','model':'test','base_url':'https://example.com','api_key':'key'})
            app = create_app(store=settings, model_factory=lambda _: Model(), agent_run=run_agent, paths=paths)
            handler = next(route.handler for route in app.router.routes() if route.resource.canonical == '/api/ws' and route.method == 'GET')
            socket = Socket()
            async with running_app(app):
                with patch('kkbot.plugins.server.websocket.web.WebSocketResponse', return_value=socket):
                    await handler(object())
            types = [event.get('type') for event in socket.events]
            self.assertLess(types.index('approval_request'), types.index('approval_resolved'))
            result = next(event for event in socket.events if event.get('type') == 'tool_result')
            self.assertEqual(result['content']['stdout'], 'approved')
            self.assertIn('response', types)

    async def test_bash_reuses_running_python_environment(self):
        import sys
        with tempfile.TemporaryDirectory() as root:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root), web_shell=True, execution_mode='auto'))
            command = 'python -c "import sys; print(sys.prefix)"'
            with patch.dict('os.environ', {'PYTHONHOME':'/wrong', 'PYTHONPATH':'/wrong', 'VIRTUAL_ENV':'/wrong'}):
                result = await registry.invoke('bash', json.dumps({'command': command}))
            self.assertEqual(result['exit_code'], 0, result)
            self.assertEqual(result['stdout'].strip(), sys.prefix)

    @unittest.skipUnless(os.environ.get('KKBOT_TEST_MACOS_SANDBOX') == '1', 'requires a real macOS sandbox')
    async def test_real_sandbox_python_and_workspace_boundary(self):
        import sys
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            workspace = base / 'workspace'
            workspace.mkdir()
            secret = base / 'outside.txt'
            secret.write_text('outside')
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=workspace, web_shell=True, execution_mode='safe'))
            result = await registry.invoke('bash', json.dumps({'command': 'python3 -c "import sys; print(sys.prefix)"'}))
            self.assertEqual(result['exit_code'], 0, result)
            self.assertEqual(result['stdout'].strip(), sys.prefix)
            result = await registry.invoke('bash', json.dumps({'command': 'cat ../outside.txt'}))
            self.assertNotEqual(result['exit_code'], 0, result)
            result = await registry.invoke('bash', json.dumps({'command': 'touch ../outside-created'}))
            self.assertNotEqual(result['exit_code'], 0, result)
            self.assertFalse((base / 'outside-created').exists())

    @unittest.skipUnless(os.environ.get('KKBOT_TEST_MACOS_NETWORK') == '1', 'requires macOS sandbox and network')
    async def test_real_sandbox_dns_and_https(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(directory).resolve(), web_shell=True, execution_mode='safe'))
            result = await registry.invoke('bash', json.dumps({'command':
                'curl -sS -o /dev/null --max-time 15 -w "%{http_code}" https://images.unsplash.com/'}))
            self.assertEqual(result['exit_code'], 0, result)
            self.assertNotEqual(result['stdout'], '000', result)

    async def test_missing_python_fails_before_system_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root), web_shell=True, execution_mode='auto'))
            with patch('kkbot.plugins.tools.bash.main.sys.prefix', str(Path(root) / 'missing')):
                result = await registry.invoke('bash', json.dumps({'command': 'python3 --version'}))
            self.assertEqual(result['exit_code'], 126)
            self.assertIn('kkbot Python 环境不可访问', result['stderr'])

    async def test_missing_pip_does_not_fall_back_to_global_path(self):
        import sys
        with tempfile.TemporaryDirectory() as root:
            venv = Path(root) / '.venv'
            (venv / 'bin').mkdir(parents=True)
            (venv / 'bin' / 'python3').symlink_to(sys.executable)
            outside = Path(root) / 'outside-bin'
            outside.mkdir()
            pip = outside / 'pip3'
            pip.write_text('#!/bin/sh\necho global-pip-ran\n')
            pip.chmod(0o700)
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root)))
            with patch('kkbot.plugins.tools.bash.main.sys.prefix', str(venv)), patch.dict('os.environ', {'PATH': str(outside)}):
                result = await registry.invoke('bash', json.dumps({'command': 'command pip3 list'}))
            self.assertEqual(result['exit_code'], 127, result)
            self.assertEqual(result['stdout'], '')
            self.assertIn(f'uv pip install --python {venv}/bin/python3', result['hint'])

    async def test_missing_dependencies_get_hints_even_if_shell_masks_exit_code(self):
        import sys
        with tempfile.TemporaryDirectory() as root:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root)))
            command = 'python3 -c "import kkbot_missing_test_module" 2>&1 || true'
            result = await registry.invoke('bash', json.dumps({'command': command}))
            self.assertEqual(result['exit_code'], 0, result)
            self.assertIn(f'uv pip install --python {sys.prefix}/bin/python3', result['hint'])
            result = await registry.invoke('bash', json.dumps({'command': 'kkbot-missing-test-command || true'}))
            self.assertIn('若它是系统工具', result['hint'])

    async def test_uv_run_does_not_create_a_project_environment(self):
        import shutil
        import sys
        if not shutil.which('uv'):
            self.skipTest('uv is not on PATH')
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'pyproject.toml').write_text('[project]\nname="example"\nversion="0.1.0"\n')
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(root), web_shell=True, execution_mode='auto'))
            result = await registry.invoke('bash', json.dumps({'command':'uv run python -c "import sys; print(sys.prefix)"'}))
            self.assertEqual(result['exit_code'], 0, result)
            self.assertEqual(result['stdout'].strip(), sys.prefix)
            self.assertFalse(Path(root, '.venv').exists())
