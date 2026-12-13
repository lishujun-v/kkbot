import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.plugins.agent.service import Config, run_agent
from kkbot.plugins.agent.tools.bash.git import _installed_git
from kkbot.plugins.inbox.main import Inbox
from kkbot.plugins.tools.registry import ToolRegistry
from kkbot.plugins.tools.bash.main import register_bash


class ShellRunnerTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(sys.platform == 'darwin', 'requires macOS Git launcher')
    async def test_missing_git_reports_error_without_invoking_launcher(self):
        # 场景是「本机没有已安装的 Git，PATH 上只剩 Apple 的 /usr/bin/git 桩」。
        # 桩被直接执行会弹出安装 Developer Tools 的图形对话框并挂住，所以必须走兜底提示。
        # PATH 要自己固定：宿主环境里已有的 git（包括外层 kkbot 注入的 kkbot-git-* 包装目录）
        # 会让 bash 工具判定「已有可用 git」而跳过包装注入，兜底分支根本不会执行。
        with tempfile.TemporaryDirectory() as tmp:
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=Path(tmp)))
            with patch('kkbot.plugins.agent.tools.bash.git._installed_git', return_value=None), \
                    patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
                result = await registry.invoke('bash', json.dumps({'command': 'git --version'}))
            self.assertEqual(result['exit_code'], 127, result)
            self.assertIn('找不到已安装的 Git', result['stderr'])
            self.assertEqual(result['stdout'], '', result)

    async def test_default_tool_and_finalization(self):
        class Model:
            def __init__(self):
                self.definitions = []

            async def complete(self, messages, tools):
                self.definitions.append([tool['function']['name'] for tool in tools])
                if tools:
                    return {'role': 'assistant', 'tool_calls': [{'id': '1', 'type': 'function',
                        'function': {'name': 'bash', 'arguments': '{"cmd":"printf hello"}'}}]}
                return {'role': 'assistant', 'content': json.loads(messages[-2]['content'])['stdout']}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = Model()
            result = await run_agent('test', model, Config(data_dir=root, workdir=root, max_iterations=1))
            advertised, finalization = model.definitions
            self.assertIn('bash', advertised)
            self.assertIn('subagent', advertised)
            self.assertEqual(finalization, [])
            self.assertEqual(result['stop_reason'], 'iteration_limit')
            self.assertTrue(result['final_answer'].endswith('\n\nhello'))

    async def test_deadline_aliases_and_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'sub').mkdir()
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=root))
            async def invoke(**args):
                return await registry.invoke('bash', json.dumps(args))
            result = await invoke(cmd='printf ok > sample; cat sample', workdir='sub', shell='sh')
            self.assertEqual(result['stdout'], 'ok')
            self.assertEqual((root / 'sub/sample').read_text(), 'ok')
            outside = await invoke(command='pwd', working_dir='..')
            self.assertEqual(Path(outside['stdout'].strip()).resolve(), root.resolve().parent)
            self.assertIn('error', await invoke(command='pwd', max_runtime=1, timeout=1))
            result = await invoke(command='printf started; sleep 60', timeout=1)
            self.assertEqual(result['stdout'], 'started')
            self.assertIn('timed out', result['error'])

    async def test_cross_connection_session_order_and_cancellation(self):
        lanes = {}
        first, second = Inbox(lanes=lanes), Inbox(lanes=lanes)
        start = asyncio.Event()
        other = asyncio.Event()
        following = asyncio.Event()

        async def hold():
            start.set()
            await asyncio.Event().wait()

        async def mark(event):
            event.set()

        first.submit('a', hold, 'same')
        await asyncio.wait_for(start.wait(), 1)
        second.submit('b', lambda: mark(following), 'same')
        second.submit('c', lambda: mark(other), 'different')
        await asyncio.wait_for(other.wait(), 1)
        self.assertFalse(following.is_set())
        await first.close()
        await asyncio.wait_for(following.wait(), 1)
        await second.close()
        self.assertFalse(lanes)

    @unittest.skipUnless(Path('/usr/bin/sandbox-exec').exists(), 'requires macOS Seatbelt')
    async def test_web_shell_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / 'workspace'
            ws.mkdir()
            (ws / 'sessions').mkdir()
            (root / 'secret').write_text('private')
            registry = ToolRegistry()
            register_bash(registry, Config(workdir=ws, web_shell=True))
            async def shell(command):
                return await registry.invoke('bash', json.dumps({'command': command}))
            result = await shell('printf ok | cat > sample && cat sample')
            self.assertEqual(result['stdout'], 'ok', result)
            if _installed_git():
                result = await shell("python3 -c 'import subprocess; subprocess.run([\"git\", \"--version\"], check=True)'"
                                     " && git init -q && git status --porcelain")
                self.assertEqual(result['exit_code'], 0, result)
                self.assertIn('git version', result['stdout'])
                self.assertIn('?? sample', result['stdout'])
            self.assertNotEqual((await shell('cat ../secret'))['exit_code'], 0)
            self.assertIn('error', await registry.invoke('bash', json.dumps({'command': 'pwd', 'working_dir': '..'})))
            self.assertNotEqual((await shell('printf denied > sessions/blocked'))['exit_code'], 0)
            self.assertFalse((ws / 'sessions/blocked').exists())
