from tests.model_helpers import configure_model
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.plugins.settings.paths import AppPaths, initialize
from kkbot.plugins.settings.store import SettingsStore


class PathsTests(unittest.TestCase):
    def test_ui_preferences_are_validated_and_persisted_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(Path(tmp) / 'settings.yaml')
            self.assertEqual(store.ui_preferences()['send_key'], 'enter')
            self.assertEqual(store.save_ui_preferences({'send_key': 'mod-enter'})['send_key'], 'mod-enter')
            self.assertEqual(SettingsStore(store.path).ui_preferences()['send_key'], 'mod-enter')
            with self.assertRaises(ValueError):
                store.save_ui_preferences({'send_key': 'invalid'})
            self.assertEqual(store.ui_preferences()['send_key'], 'mod-enter')
            self.assertFalse(store.path.exists())

    def test_model_settings_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = AppPaths(Path(tmp) / '.kkbot')
            initialize(paths, legacy_data=Path(tmp) / 'missing')
            store = SettingsStore(paths.settings)
            configure_model(store, {'provider': 'anthropic', 'model': 'model-a',
                        'base_url': 'https://example.com/v1', 'api_key': 'secret'})
            initialize(paths, legacy_data=Path(tmp) / 'missing')
            restarted = SettingsStore(paths.settings)
            loaded = restarted.load()
            self.assertEqual({k: loaded[k] for k in ('provider', 'model', 'base_url', 'api_key')},
                             {'provider': 'anthropic', 'model': 'model-a', 'base_url': 'https://example.com/v1', 'api_key': 'secret'})

    def test_first_run_migrates_and_never_overwrites_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / 'old-data'
            (legacy / 'skills' / 'example').mkdir(parents=True)
            (legacy / 'skills' / 'example' / 'SKILL.md').write_text('skill')
            (legacy / 'settings.json').write_text('{"model":"old"}')
            (legacy / 'system_prompt.txt').write_text('my prompt')
            (legacy / 'memory.md').write_text('my memory')
            paths = AppPaths(root / '.kkbot')
            initialize(paths, legacy_data=legacy)
            self.assertFalse(paths.settings.exists())
            self.assertEqual((paths.data / 'system_prompt.md').read_text(), 'my prompt')
            self.assertEqual((paths.data / 'memory.md').read_text(), 'my memory')
            self.assertEqual((paths.data / 'skills' / 'example' / 'SKILL.md').read_text(), 'skill')
            self.assertTrue(paths.workspace.is_dir())
            self.assertTrue(paths.plugins.is_file())
            paths.settings.write_text('new setting')
            paths.plugins.write_text('new plugins')
            (paths.data / 'system_prompt.md').write_text('new prompt')
            initialize(paths, legacy_data=legacy)
            self.assertEqual(paths.settings.read_text(), 'new setting')
            self.assertEqual(paths.plugins.read_text(), 'new plugins')
            self.assertEqual((paths.data / 'system_prompt.md').read_text(), 'new prompt')
            self.assertEqual((legacy / 'settings.json').read_text(), '{"model":"old"}')

    def test_default_root_is_in_home_and_fresh_defaults_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('pathlib.Path.home', return_value=Path(tmp)):
                paths = initialize(legacy_data=Path(tmp) / 'missing')
            self.assertEqual(paths.root, Path(tmp) / '.kkbot')
            self.assertTrue((paths.data / 'system_prompt.md').is_file())
            self.assertTrue((paths.data / 'skills').is_dir())
            self.assertFalse(paths.settings.exists())

    def test_migrate_existing_yaml_user_configuration(self):
        from kkbot.config_io import read_mapping
        with tempfile.TemporaryDirectory() as tmp:
            paths = AppPaths(Path(tmp))
            (paths.root / 'plugins.toml').write_text('[plugins.custom]\nenabled = false')
            (paths.root / 'settings.json').write_text('{"provider": "anthropic", "api_key":"test"}')
            initialize(paths)
            self.assertFalse(read_mapping(paths.plugins)['plugins']['custom']['enabled'])
            self.assertFalse(paths.settings.exists())
            legacy_graph = paths.root / 'graph.yaml'
            legacy_graph.write_text('custom old configuration')
            initialize(paths)
            self.assertEqual(legacy_graph.read_text(), 'custom old configuration')

    def test_existing_txt_prompt_migrates_once_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = AppPaths(Path(tmp) / '.kkbot')
            paths.data.mkdir(parents=True)
            (paths.data / 'system_prompt.txt').write_text('existing custom prompt')
            initialize(paths, legacy_data=Path(tmp) / 'missing')
            prompt = paths.data / 'system_prompt.md'
            self.assertEqual(prompt.read_text(), 'existing custom prompt')
            prompt.write_text('updated markdown')
            initialize(paths, legacy_data=Path(tmp) / 'missing')
            self.assertEqual(prompt.read_text(), 'updated markdown')
