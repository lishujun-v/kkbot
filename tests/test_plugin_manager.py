import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.config_io import read_mapping, yaml_text
from kkbot.cordis import PluginError, Runtime
from kkbot.plugins.loader import load_plugin_registry, mount_plugins
from kkbot.plugins.settings.paths import AppPaths, initialize


class PluginManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_external_lifecycle_and_dependency_protection(self):
        with tempfile.TemporaryDirectory() as directory, patch('pathlib.Path.home', return_value=Path(directory)):
            paths = initialize(AppPaths.default(), legacy_data=Path(directory) / 'missing')
            package = Path(directory) / 'test_external_plugin'
            package.mkdir()
            (package / '__init__.py').write_text('')
            (package / 'config.yaml').write_text('{}\n')
            (package / 'main.py').write_text('''from kkbot.plugins.base import Plugin
class External(Plugin):
    name = "external"
    provides = ("external.service",)
    def setup(self, ctx): ctx.provide("external.service", 42)
class Consumer(Plugin):
    name = "consumer"
    inject = ("external.service",)
    def setup(self, ctx): pass
''')
            data = read_mapping(paths.plugins)
            data['plugins']['external'] = {'entry':'test_external_plugin.main:External', 'enabled':False}
            data['plugins']['consumer'] = {'entry':'test_external_plugin.main:Consumer', 'enabled':False}
            paths.plugins.write_text(yaml_text(data))
            with patch.object(sys, 'path', [directory, *sys.path]):
                runtime = Runtime()
                try:
                    await mount_plugins(runtime, load_plugin_registry(paths.plugins))
                    manager = runtime.get_service('plugin.manager')
                    with self.assertRaises(ValueError): await manager['change']('server', False)
                    await manager['change']('external', True)
                    self.assertEqual(runtime.get_service('external.service'), 42)
                    await manager['change']('consumer', True)
                    with self.assertRaises(PluginError): await manager['change']('external', False)
                    self.assertEqual(runtime.get_service('external.service'), 42)
                    await manager['change']('consumer', False)
                    await manager['change']('external', False)
                    with self.assertRaises(PluginError): runtime.get_service('external.service')
                    self.assertFalse(read_mapping(paths.plugins)['plugins']['external']['enabled'])
                finally:
                    await runtime.close()
                    sys.modules.pop('test_external_plugin.main', None)
                    sys.modules.pop('test_external_plugin', None)

    async def test_marketplace_skill_toggle(self):
        import json
        from kkbot.plugins.plugin_manager.packages import install
        from kkbot.plugins.skills.nodes import discover_skills
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory, patch('pathlib.Path.home', return_value=Path(directory)):
            paths = initialize()
            repo = Path(directory) / 'market'
            manifest = repo / '.claude-plugin/marketplace.json'
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({'name': 'studio', 'plugins': [
                {'name': 'film', 'source': './plugin'}]}))
            skill = repo / 'plugin/skills/render/SKILL.md'
            skill.parent.mkdir(parents=True)
            skill.write_text('Render frames.')
            runtime = Runtime()
            try:
                await mount_plugins(runtime, load_plugin_registry(paths.plugins))
                manager = runtime.get_service('plugin.manager')
                package = install(paths.root / 'plugins', str(repo))
                config = SimpleNamespace(workdir=paths.workspace, data_dir=paths.data)
                for enabled in (True, False, True):
                    await manager['change'](package.name, enabled)
                    row = next(p for p in manager['list']() if p['name'] == package.name)
                    self.assertEqual(row['enabled'], enabled)
                    self.assertEqual('film@studio:render' in discover_skills(config), enabled)
            finally:
                await runtime.close()
