import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from kkbot.cli import start
from kkbot import cli
from kkbot.cordis import PluginError, Runtime
from kkbot.plugins.base import Plugin
from kkbot.plugins.loader import load_plugin_registry, resolve_plugin, mount_plugins
from kkbot.plugins.settings.paths import initialize

from kkbot.config_io import read_mapping

REGISTRY = Path(__file__).resolve().parents[1] / 'kkbot' / 'plugins.yaml'


class RegistryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        home_path = Path(self.home.name)
        home_patch = patch('pathlib.Path.home', return_value=home_path)
        home_patch.start()
        self.addCleanup(home_patch.stop)
        init_patch = patch('kkbot.cli.initialize', side_effect=lambda: initialize(legacy_data=home_path / 'no-legacy'))
        init_patch.start()
        self.addCleanup(init_patch.stop)

    async def test_start_composes_server_dependencies(self):
        with patch('kkbot.plugins.server.http.serve', new_callable=AsyncMock) as serve:
            await start(9876)
        serve.assert_awaited_once()
        self.assertEqual(serve.call_args.args, (9876,))
        self.assertTrue(callable(serve.call_args.kwargs['agent_run']))
        self.assertTrue(callable(serve.call_args.kwargs['model_factory']))
        self.assertTrue(hasattr(serve.call_args.kwargs['store'], 'load'))

    def test_cli_starts_in_background_by_default(self):
        with patch.object(sys, 'argv', ['kkbot', 'start', '--port', '9876']), \
                patch('kkbot.daemon.cmd_start', return_value=0) as launch, \
                self.assertRaises(SystemExit) as result:
            cli.main()
        self.assertEqual(result.exception.code, 0)
        launch.assert_called_once_with(9876)

    async def test_cli_passes_port_to_start(self):
        # main owns an event loop, so exercise it in a worker thread.
        import asyncio
        with patch.object(sys, 'argv', ['kkbot', 'start', '--foreground', '--port', '9876']), \
                patch('kkbot.plugins.server.http.serve', new_callable=AsyncMock) as serve:
            await asyncio.to_thread(cli.main)
        serve.assert_awaited_once()
        self.assertEqual(serve.call_args.args, (9876,))

    async def test_registry_and_application_services(self):
        entries = read_mapping(REGISTRY)['plugins']
        self.assertNotIn('inbox', entries)
        self.assertIn('tool-catalog', entries)
        instances = load_plugin_registry(REGISTRY)
        self.assertEqual({p.name for p in instances}, {'logging', 'settings', 'model', 'agent', 'server', 'inspection',
                                                       'session', 'plugin-manager', 'discussion', 'agent-sdk', 'agent-server', 'desktop'})
        # Sinks have to exist before any plugin that logs is mounted.
        self.assertEqual(instances[0].name, 'logging')
        for name, entry in entries.items():
            self.assertIn('.main:', entry['entry'])
            cls = resolve_plugin(entry['entry'])
            self.assertTrue(issubclass(cls, Plugin))
            self.assertEqual(cls.name, name)
            package = importlib.import_module(entry['entry'].split(':')[0])
            self.assertTrue(Path(package.__file__).with_name('config.yaml').exists())
        runtime = Runtime()
        try:
            await mount_plugins(runtime, instances)
            for service in ('settings', 'model', 'agent', 'server', 'web.discussions'):
                self.assertIsNotNone(runtime.get_service(service))
        finally:
            await runtime.close()
        with self.assertRaises(PluginError):
            runtime.get_service('server')

    def test_builtin_plugin_packages_have_uniform_entries(self):
        root = REGISTRY.parent / 'plugins'
        for init in root.rglob('__init__.py'):
            if init.parent == root or init.parent.name in {'messaging', 'sessions', 'observability'}:
                continue
            self.assertTrue(init.with_name('main.py').is_file(), str(init))
            self.assertTrue(init.with_name('config.yaml').is_file(), str(init))

    def test_retired_search_entry_does_not_break_existing_registry(self):
        paths = initialize()
        with paths.plugins.open('a') as stream:
            stream.write('  baidu-search:\n    enabled: true\n'
                         '    entry: kikibot.plugins.tools.baidu_search.main:BaiduSearchPlugin\n')
        self.assertNotIn('baidu-search', {plugin.name for plugin in load_plugin_registry(paths.plugins)})

    def test_existing_registry_and_imports_resolve_to_moved_plugins(self):
        paths = initialize()
        original = paths.plugins.read_text().replace(
            'kkbot.plugins.observability.inspection.main:', 'kikibot.plugins.inspection.main:'
        ).replace('kkbot.plugins.sessions.session.main:', 'kikibot.plugins.session:')
        paths.plugins.write_text(original)
        plugins = {plugin.name: type(plugin) for plugin in load_plugin_registry(paths.plugins)}
        self.assertIs(plugins['inspection'], resolve_plugin(
            'kkbot.plugins.observability.inspection.main:InspectionPlugin'))
        self.assertIs(plugins['session'], resolve_plugin('kkbot.plugins.sessions.session:SessionPlugin'))
        self.assertIs(importlib.import_module('kkbot.plugins.tools.bash.main'),
                      importlib.import_module('kkbot.plugins.agent.tools.bash.main'))
        self.assertEqual(paths.plugins.read_text(), original)

    async def test_defaults_overrides_and_disabled_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / 'registry_test_plugin'
            package.mkdir()
            (package / '__init__.py').write_text('''from kkbot.plugins.base import Plugin
class Example(Plugin):
    name = "example"
    config_schema = {"type": "object", "properties": {"nested": {"type": "object"}}, "required": ["nested"], "additionalProperties": False}
    def setup(self, ctx): pass
''')
            (package / 'config.toml').write_text('[nested]\na = 1\nb = 2\n')
            registry = root / 'plugins.toml'
            registry.write_text('''[plugins.example]
enabled = true
entry = "registry_test_plugin:Example"
[plugins.example.config.nested]
b = 3
[plugins.disabled]
enabled = false
entry = "does_not_exist:Plugin"
''')
            with patch.object(sys, 'path', [tmp, *sys.path]):
                try:
                    plugins = load_plugin_registry(registry)
                    self.assertEqual(plugins[0].config, {'nested': {'a': 1, 'b': 3}})
                    (package / 'config.toml').unlink()
                    with self.assertRaisesRegex(PluginError, 'example: cannot read default'):
                        load_plugin_registry(registry)
                finally:
                    sys.modules.pop('registry_test_plugin', None)
