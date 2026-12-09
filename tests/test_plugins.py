import unittest
import tempfile
import sys
from pathlib import Path
from unittest.mock import patch
from kkbot.plugins.agent.service import run_agent
from kkbot.cordis import PluginError, Runtime
from kkbot.plugins.agent.orchestrator import Result
from kkbot.plugins import DEFAULT_PLUGINS, PromptPlugin
from kkbot.plugins.loader import create_plugins, mount_plugins, validate_plugins
from kkbot.plugins.settings.paths import AppPaths, initialize


class Model:
    async def complete(self, messages, tools):
        return {'role': 'assistant', 'content': messages[0]['content']}


class CustomPrompt(PromptPlugin):
    name = 'custom-prompt'

    def setup(self, ctx):
        async def prompt(_):
            return Result(set={'system_prompt': 'custom plugin prompt'})
        ctx.provide('node.prompt', prompt)


class PluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        path = Path(home.name)
        home_patch = patch('pathlib.Path.home', return_value=path)
        home_patch.start()
        self.addCleanup(home_patch.stop)
        init_patch = patch('kkbot.plugins.agent.service.initialize',
                           side_effect=lambda: initialize(AppPaths(path / '.kkbot'), legacy_data=path / 'missing'))
        init_patch.start()
        self.addCleanup(init_patch.stop)

    async def test_import_external_plugin_package_and_run(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / 'custom_prompt'
            package.mkdir()
            (package / '__init__.py').write_text("""
from kkbot.plugins.agent.orchestrator import Result
from kkbot.plugins.prompt import PROMPT_NODE

class Plugin:
    name = 'external-prompt'
    version = '1.0.0'
    api_version = '1'
    requires = ()
    provides = (PROMPT_NODE,)
    config_schema = {'type': 'object', 'properties': {'text': {'type': 'string'}},
                     'required': ['text'], 'additionalProperties': False}
    def __init__(self, config): self.text = config['text']
    def setup(self, ctx):
        async def prompt(_): return Result(set={'system_prompt': self.text})
        ctx.provide(PROMPT_NODE, prompt)
""", encoding='utf-8')
            with patch.object(sys, 'path', [directory, *sys.path]):
                try:
                    plugins = ['custom_prompt' if cls is PromptPlugin else cls for cls in DEFAULT_PLUGINS]
                    result = await run_agent('hi', Model(), plugins=plugins,
                                             plugin_configs={'external-prompt': {'text': 'external works'}})
                    self.assertIn('external works', result['final_answer'])
                    self.assertEqual(create_plugins(['custom_prompt:Plugin'],
                        {'external-prompt': {'text': 'ok'}})[0].name, 'external-prompt')
                finally:
                    sys.modules.pop('custom_prompt', None)

    async def test_invalid_import_reports_plugin_reference(self):
        with self.assertRaisesRegex(PluginError, 'Cannot import plugin'):
            create_plugins(['nonexistent_kkbot_plugin'])
        with self.assertRaisesRegex(PluginError, 'plugin entry must be a class'):
            create_plugins(['kkbot.plugins.prompt:PROMPT_NODE'])

    async def test_replace_prompt_plugin(self):
        plugins = [CustomPrompt if cls is PromptPlugin else cls for cls in DEFAULT_PLUGINS]
        result = await run_agent('hi', Model(), plugins=plugins)
        self.assertIn('custom plugin prompt', result['final_answer'])

    async def test_missing_dependency_and_duplicate_provider(self):
        with self.assertRaisesRegex(PluginError, 'missing services'):
            validate_plugins([PromptPlugin({})])
        with self.assertRaisesRegex(PluginError, 'duplicate provider'):
            validate_plugins([PromptPlugin({}), CustomPrompt({})])

    async def test_failed_activation_cleans_provided_service(self):
        class Broken(CustomPrompt):
            provides = ('node.prompt', 'node.extra')
        runtime = Runtime()
        # The host dependency is supplied by a minimal provider.
        class Host(CustomPrompt):
            name = 'host'
            requires = ()
            provides = ('agent.environment',)
            def setup(self, ctx): ctx.provide('agent.environment', None)
        try:
            with self.assertRaisesRegex(PluginError, 'differ from declaration'):
                await mount_plugins(runtime, [Host({}), Broken({})])
            with self.assertRaises(PluginError):
                runtime.get_service('node.prompt')
        finally:
            await runtime.close()
