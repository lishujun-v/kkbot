"""The loguru base layer and the plugin that configures it."""
import ast
import io
import logging
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from loguru import logger

from kkbot import cli
from kkbot.config_io import read_mapping, yaml_text
from kkbot.cordis import Runtime
from kkbot.plugins.loader import load_plugin_registry
from kkbot.plugins.observability import logging as logs
from kkbot.plugins.observability.logging import LoggingPlugin
from kkbot.plugins.settings.paths import initialize

REGISTRY = Path(__file__).resolve().parents[1] / 'kkbot' / 'plugins.yaml'
AGENT_REGISTRY = REGISTRY.parent / 'plugins' / 'agent_access' / 'server' / 'plugins.yaml'
PLUGIN_CONFIG = REGISTRY.parent / 'plugins' / 'observability' / 'logging' / 'config.yaml'
# The plugins a running server logs from the most; they have to stay distinguishable.
GROUPS = ('agent', 'discussion', 'creation', 'kkapps', 'model', 'observability.trace',
          'scheduler', 'server', 'sessions.commands')


class LoguruBaseTests(unittest.TestCase):
    """Every case owns the process-wide sinks, so they are always released again."""

    def setUp(self):
        self.stream = io.StringIO()
        self.addCleanup(logs.close)
        patcher = patch.dict('os.environ', {'NO_COLOR': '', 'KKBOT_LOG_COLOR': ''})
        patcher.start()
        self.addCleanup(patcher.stop)

    def configure(self, **options):
        options.setdefault('stream', self.stream)
        options.setdefault('color', False)
        return logs.configure(**options)

    def test_one_plugin_keeps_one_colour_and_the_busy_ones_differ(self):
        for name in ('kkbot.plugins.model', 'kkbot.plugins.model.nodes', 'kkbot.plugins.model.retry'):
            self.assertEqual(logs.color_for('model'), logs.color_for(name), name)
        self.assertEqual(len({logs.color_for(f'kkbot.plugins.{name}.main') for name in GROUPS}), len(GROUPS))
        # A directory that only groups plugins must not merge the ones below it.
        self.assertNotEqual(logs.color_for('kkbot.plugins.observability.trace'),
                            logs.color_for('kkbot.plugins.observability.inspection'))
        self.assertNotEqual(logs.color_for('kkbot.plugins.agent.service'),
                            logs.color_for('kkbot.plugins.agent_access.server.main'))
        self.assertTrue(logs.color_for('model').startswith('\x1b[38;5;'))

    def test_console_line_carries_the_plugin_label_and_its_colour(self):
        self.configure(color=True)
        logs.get_logger('kkbot.plugins.model.nodes').info('Model request started model={} tokens={:.2f}', 'gpt', 1.5)
        text = self.stream.getvalue()
        self.assertIn('Model request started model=gpt tokens=1.50', text)
        self.assertIn('model.nodes', text)
        self.assertIn(logs.color_for('model'), text)
        self.assertIn(logs.RESET, text)

    def test_plain_console_and_file_sink_carry_no_escape_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'logs' / 'kkbot.log'
            self.configure(color=False, file=target)
            logs.get_logger('kkbot.plugins.server.websocket').info('WebSocket connected run_id={}', 7)
            text = self.stream.getvalue()
            self.assertIn('WebSocket connected run_id=7', text)
            self.assertNotIn('\x1b[', text)
            written = target.read_text(encoding='utf-8')
            self.assertIn('server.websocket | WebSocket connected run_id=7', written)
            self.assertNotIn('\x1b[', written)
            # A log file can quote model payloads, so it stays owner-only like the rest of ~/.kkbot.
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.parent.stat().st_mode & 0o777, 0o700)

    def test_configuring_twice_does_not_duplicate_output(self):
        self.configure()
        self.configure()
        self.assertEqual(logs.status()['handlers'], 1)
        logs.get_logger('kkbot.plugins.scheduler').info('Scheduled task dispatch failed id={}', 'abc')
        self.assertEqual(self.stream.getvalue().count('Scheduled task dispatch failed id=abc'), 1)

    def test_level_filters_and_an_unknown_level_falls_back_to_info(self):
        self.configure(level='WARNING')
        logs.get_logger('kkbot.plugins.agent').info('run={} started', 'a')
        logs.get_logger('kkbot.plugins.agent').warning('run={} cancelled', 'a')
        self.assertEqual(self.stream.getvalue().count('run='), 1)
        self.assertIn('run=a cancelled', self.stream.getvalue())
        self.configure(level='LOUDER_THAN_CRITICAL')
        self.assertEqual(logs.status()['level'], logs.DEFAULT_LEVEL)

    def test_colour_follows_the_environment_when_not_set_explicitly(self):
        with patch.dict('os.environ', {'NO_COLOR': '1'}):
            logs.configure(stream=self.stream)
            self.assertFalse(logs.status()['color'])
            logger.info('Piped output stays plain')
        with patch.dict('os.environ', {'KKBOT_LOG_COLOR': '1'}):
            logs.configure(stream=self.stream)
            self.assertTrue(logs.status()['color'])
            logger.info('A forced colour run')
        plain, coloured = self.stream.getvalue().splitlines()
        self.assertIn('Piped output stays plain', plain)
        self.assertNotIn('\x1b[', plain)
        self.assertIn('A forced colour run', coloured)
        self.assertIn('\x1b[', coloured)

    def test_third_party_stdlib_records_keep_their_own_label_and_colour(self):
        self.configure(color=True)
        logging.getLogger('aiohttp.access').warning('GET / 200 in %sms', 12)
        text = self.stream.getvalue()
        self.assertIn('GET / 200 in 12ms', text)
        self.assertIn('aiohttp.access', text)
        self.assertIn(logs.color_for('aiohttp.access'), text)
        self.assertEqual(logs.status()['intercept'], True)

    def test_library_debug_records_only_pass_on_a_verbose_run(self):
        self.configure(level='INFO')
        self.assertEqual(logging.getLogger().level, logging.WARNING)
        logging.getLogger('asyncio.events').debug('Using selector: KqueueSelector')
        self.assertEqual(self.stream.getvalue(), '')
        self.configure(level='DEBUG')
        logging.getLogger('asyncio.events').debug('Using selector: KqueueSelector')
        self.assertIn('Using selector: KqueueSelector', self.stream.getvalue())

    def test_exception_logs_render_a_traceback(self):
        self.configure()
        try:
            raise ValueError('Model stream payload was truncated')
        except ValueError:
            logs.get_logger('kkbot.plugins.model.streaming').exception('Model stream failed')
        text = self.stream.getvalue()
        self.assertIn('Model stream failed', text)
        self.assertIn('Traceback', text)
        self.assertIn('ValueError: Model stream payload was truncated', text)

    def test_close_leaves_a_fallback_sink_and_removes_the_bridge(self):
        self.configure()
        self.assertEqual(len([h for h in logging.getLogger().handlers
                              if isinstance(h, logs.StdlibToLoguru)]), 1)
        self.assertTrue(logs.status()['intercept'])
        with patch.object(sys, 'stderr', io.StringIO()) as stderr:
            logs.close()
            self.assertEqual(logs.status(), {'level': None, 'color': None, 'handlers': 0, 'intercept': False})
            logger.error('Nothing else is listening')
            self.assertIn('Nothing else is listening', stderr.getvalue())
        self.assertEqual([h for h in logging.getLogger().handlers if isinstance(h, logs.StdlibToLoguru)], [])

    def test_a_logger_that_never_bound_still_renders(self):
        self.configure()
        logger.info('Started without a plugin identity')
        self.assertIn('kkbot | Started without a plugin identity', self.stream.getvalue())


class LoggingPluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stream = io.StringIO()
        self.addCleanup(logs.close)

    async def mount(self, config):
        runtime = Runtime()
        try:
            await runtime.mount(LoggingPlugin(config))
        except BaseException:
            await runtime.close()
            raise
        self.addCleanup(runtime.close)
        return runtime

    async def test_configuration_becomes_the_sinks_and_is_reversible(self):
        runtime = await self.mount({'level': 'WARNING', 'color': True})
        service = runtime.get_service('logging')
        self.assertEqual(service.status(), {'level': 'WARNING', 'color': True, 'handlers': 1, 'intercept': True,
                                            'file': None, 'rotation': logs.DEFAULT_ROTATION,
                                            'retention': logs.DEFAULT_RETENTION})
        service.reconfigure(level='CRITICAL')
        self.assertEqual(logs.status()['level'], 'CRITICAL')
        await runtime.close()
        self.assertEqual(logs.status(), {'level': None, 'color': None, 'handlers': 0, 'intercept': False})

    async def test_the_mounted_plugin_formats_what_other_plugins_log(self):
        with patch.object(sys, 'stderr', self.stream):
            await self.mount({'level': 'INFO', 'color': False})
            logs.get_logger('kkbot.plugins.discussion.service').info('Discussion {} failed in round {}', 'd1', 2)
            logging.getLogger('aiohttp.access').warning('GET / 200')
        text = self.stream.getvalue()
        self.assertIn('discussion.service | Discussion d1 failed in round 2', text)
        self.assertIn('aiohttp.access | GET / 200', text)

    async def test_the_shipped_defaults_are_a_plain_info_run_without_a_log_file(self):
        defaults = read_mapping(PLUGIN_CONFIG)
        self.assertEqual(defaults['level'], 'INFO')
        self.assertIsNone(defaults['file'])
        # diagnose prints local variables, which can carry model payloads.
        self.assertIs(defaults['diagnose'], False)
        with patch.object(sys, 'stderr', self.stream):
            runtime = await self.mount(defaults)
            logs.get_logger('kkbot.plugins.kkapps.http').warning('Failed to persist KKApps storage for {}', 'app-1')
        self.assertEqual(runtime.get_service('logging').status()['level'], 'INFO')
        self.assertIsNone(runtime.get_service('logging').status()['file'])
        self.assertIn('kkapps.http | Failed to persist KKApps storage for app-1', self.stream.getvalue())
        self.assertNotIn('\x1b[', self.stream.getvalue())


class LoggingRegistryTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        home_path = Path(self.home.name)
        patcher = patch('pathlib.Path.home', return_value=home_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.paths = initialize(legacy_data=home_path / 'no-legacy')
        self.addCleanup(logs.close)

    def test_both_registries_mount_logging_before_anything_that_logs(self):
        for registry in (REGISTRY, AGENT_REGISTRY):
            with self.subTest(registry=str(registry.relative_to(REGISTRY.parents[1]))):
                entries = read_mapping(registry)['plugins']
                self.assertEqual(next(iter(entries)), 'logging')
                self.assertEqual([plugin.name for plugin in load_plugin_registry(registry)][0], 'logging')

    def test_a_registry_written_before_logging_still_gets_coloured_sinks(self):
        document = read_mapping(self.paths.plugins)
        document['plugins'].pop('logging')
        self.paths.plugins.write_text(yaml_text(document), encoding='utf-8')
        self.assertEqual([plugin.name for plugin in load_plugin_registry(self.paths.plugins)][0], 'logging')
        # Compatibility happens in memory: the user's own registry is never rewritten.
        self.assertEqual(self.paths.plugins.read_text(encoding='utf-8'), yaml_text(document))

    def test_the_cli_configures_the_sinks_before_the_runtime_mounts(self):
        cases = ((['kkbot', 'start', '--foreground'], 'kkbot.cli.start', AsyncMock),
                 (['kkbot', 'desktop'], 'kkbot.cli.start', AsyncMock),
                 (['kkbot', 'agent-serve'], 'kkbot.plugins.agent_access.server.cli.serve', MagicMock))
        for argv, target, mock in cases:
            with self.subTest(argv=argv), patch.object(sys, 'argv', argv), \
                    patch(target, new=mock()) as entry:
                logs.close()
                cli.main()
                entry.assert_called_once()
                self.assertEqual(logs.status()['handlers'], 1)
                self.assertEqual(logs.status()['intercept'], True)
            logs.close()

    def test_the_legacy_entry_point_configures_the_sinks_too(self):
        import kkbot.__main__ as legacy
        with patch.object(sys, 'argv', ['kkbot', 'a prompt']), \
                patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), \
                patch('kkbot.__main__.run_agent', new_callable=AsyncMock) as run_agent:
            run_agent.return_value = {'status': 'completed', 'final_answer': 'done'}
            logs.close()
            legacy.main()
            run_agent.assert_awaited_once()
            self.assertEqual(logs.status()['handlers'], 1)
            logs.close()


class LoggingPluginBoundaryTests(unittest.TestCase):
    """Keep logging a plugin that owns its implementation and needs nothing else.

    The project rule is that everything is a plugin. Logging stays a plugin as
    long as the implementation lives in this package, the package imports no
    other plugin, and no other plugin grows its own logging path.
    """
    ROOT = Path(__file__).resolve().parents[1]
    PLUGIN_DIR = ROOT / 'kkbot' / 'plugins' / 'observability' / 'logging'
    PLUGINS_DIR = ROOT / 'kkbot' / 'plugins'
    # The base layer assembles and starts plugins; it must not log by itself.
    BASE_WITHOUT_LOGGING = ('cordis.py', 'config_io.py', '__init__.py', 'plugins/base.py',
                            'plugins/_legacy_imports.py')
    # These compose the registry or start the process, so they may mount the plugin.
    BASE_MAY_MOUNT_LOGGING = ('plugins/loader.py', 'cli.py', '__main__.py')
    LOGGING_PLUGIN = 'kkbot.plugins.observability.logging'

    @staticmethod
    def _imports(path, package, top_level_only=False):
        """Return the absolute module names a file imports, resolving relative ones."""
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        nodes = tree.body if top_level_only else ast.walk(tree)
        found = []
        for node in nodes:
            if isinstance(node, ast.Import):
                found.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    # Level 1 is the module's own package, so drop level - 1 parts.
                    parts = package.split('.')[:len(package.split('.')) - (node.level - 1)]
                    found.append('.'.join(parts + ([node.module] if node.module else [])))
                elif node.module:
                    found.append(node.module)
        return found

    def _base_imports(self, relative, top_level_only=False):
        """Resolve the imports of a base-layer file against its real package."""
        parts = relative.split('/')
        return self._imports(self.ROOT / 'kkbot' / relative,
                             '.'.join(('kkbot', *parts[:-1])), top_level_only)

    @staticmethod
    def _is_logging(name):
        """Match a logging implementation by its module name, not by a substring."""
        return name.rsplit('.', 1)[-1] in {'log', 'logs', 'logging'}

    def test_the_base_layer_owns_no_logging_implementation(self):
        self.assertFalse((self.ROOT / 'kkbot' / 'logs.py').exists(),
                         'logging belongs to the logging plugin, not to the base layer')
        for relative in self.BASE_WITHOUT_LOGGING:
            with self.subTest(module=relative):
                names = self._base_imports(relative)
                self.assertEqual([name for name in names if self._is_logging(name)], [], relative)
        for relative in self.BASE_MAY_MOUNT_LOGGING:
            with self.subTest(module=relative):
                names = self._base_imports(relative)
                # Nothing but the plugin itself: no second sink, colour or bridge.
                self.assertEqual({name for name in names if self._is_logging(name)},
                                 {self.LOGGING_PLUGIN}, relative)
        # The loader runs before the runtime exists, so it must not pay for the
        # plugin at import time; a function-local import keeps it optional.
        self.assertNotIn(self.LOGGING_PLUGIN, self._base_imports('plugins/loader.py', True))

    def test_the_logging_plugin_imports_no_other_plugin(self):
        for path in sorted(self.PLUGIN_DIR.glob('*.py')):
            package = '.'.join(path.relative_to(self.ROOT).parts[:-1])
            for name in self._imports(path, package):
                if not name.startswith('kkbot.plugins.'):
                    continue
                rest = name[len('kkbot.plugins.'):]
                self.assertTrue(rest.startswith('observability.logging') or rest == 'base',
                                f'{path.name} must not reach {name}')

    def test_importing_the_logging_plugin_pulls_in_no_other_plugin(self):
        # A subprocess proves it at runtime, not just by reading the source: no
        # reverse dependency means no circular import when a plugin imports this one.
        code = ('import sys, kkbot.plugins.observability.logging as m;'
                'print(sorted(n for n in sys.modules if n.startswith("kkbot.plugins.")))')
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                                cwd=self.ROOT, check=True)
        loaded = ast.literal_eval(result.stdout.strip())
        # Only real plugins count: a grouping directory such as ``observability`` has
        # no main.py, and ``base`` is the plugin contract every plugin imports anyway.
        others = {name for name in loaded
                  if not name.startswith(f'{self.LOGGING_PLUGIN}.') and name != self.LOGGING_PLUGIN
                  and (self.PLUGINS_DIR.joinpath(*name.split('.')[2:]) / 'main.py').exists()}
        self.assertEqual(others, set(), result.stdout + result.stderr)

    def test_every_plugin_logger_comes_from_the_logging_plugin(self):
        users = 0
        for path in sorted(self.PLUGINS_DIR.rglob('*.py')):
            if self.PLUGIN_DIR in path.parents:
                continue
            if 'get_logger(' not in path.read_text(encoding='utf-8'):
                continue
            users += 1
            package = '.'.join(path.relative_to(self.ROOT).parts[:-1])
            self.assertIn(self.LOGGING_PLUGIN, self._imports(path, package), str(path))
        self.assertGreater(users, 0, 'expected to discover modules using the logging plugin')

    def test_no_plugin_falls_back_to_the_standard_library(self):
        for path in sorted(self.PLUGINS_DIR.rglob('*.py')):
            if self.PLUGIN_DIR in path.parents:
                continue
            names = self._imports(path, '.'.join(path.relative_to(self.ROOT).parts[:-1]))
            with self.subTest(module=str(path.relative_to(self.ROOT))):
                self.assertNotIn('logging', names, 'use get_logger from the logging plugin')


__all__ = ['LoggingPluginBoundaryTests', 'LoggingPluginTests', 'LoggingRegistryTests',
           'LoguruBaseTests']
