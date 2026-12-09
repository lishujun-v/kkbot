import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from kkbot.plugins.model.providers import create_model
from kkbot.plugins.settings.store import SettingsStore


class SettingsFeaturesTests(unittest.TestCase):
    def test_thinking_budget_is_optional_and_preserves_output_space(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.yaml'
            store = SettingsStore(path)
            for protocol in ('openai', 'anthropic'):
                store.save_provider({'name':protocol, 'provider':protocol, 'base_url':'https://example.com', 'api_key':'secret'})
            value = {'provider_id':'openai', 'model':'inkling', 'max_tokens':110720, 'thinking_token_budget':4096}
            saved = store.save_profile(value)
            ident = saved['active_profile']
            self.assertEqual(saved['profiles'][0]['thinking_token_budget'], 4096)
            self.assertEqual(create_model(SettingsStore(path).select(ident)).thinking_token_budget, 4096)
            value['id'] = ident
            for invalid in (True, 0, 12.5, 110720):
                with self.assertRaises(ValueError):
                    store.save_profile({**value, 'thinking_token_budget':invalid})
            with self.assertRaises(ValueError):
                store.save_profile({**value, 'provider_id':'anthropic'})
            store.save_profile({**value, 'thinking_token_budget':None})
            self.assertNotIn('thinking_token_budget', store.select(ident))
            store.save_profile(value)
            edit = {key: setting for key, setting in value.items() if key != 'thinking_token_budget'}
            store.save_profile(edit)
            self.assertEqual(store.select(ident)['thinking_token_budget'], 4096)
            store.save_profile({**edit, 'max_tokens': 2048})
            self.assertNotIn('thinking_token_budget', store.select(ident))

    def test_provider_models_and_parameters_survive_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / 'settings.yaml')
            provider = store.save_provider({'name':'gateway','provider':'anthropic','base_url':'https://example.com','api_key':'secret'})['providers'][0]
            first = store.save_profile({'provider_id':provider['id'], 'model':'first','context_window':32000,'max_tokens':2048,'temperature':0.4})['active_profile']
            result = store.save_profile({'provider_id':provider['id'], 'model':'second'})
            second = next(p['id'] for p in result['profiles'] if p['model'] == 'second')
            self.assertEqual(result['active_profile'], first)
            from kkbot.config_io import read_mapping
            saved = read_mapping(store.path)
            self.assertEqual(set(saved), {'providers', 'models'})
            self.assertTrue(all('id' not in p for p in saved['providers']))
            self.assertTrue(all('api_key' not in p and p['provider'] == 'gateway' for p in saved['models']))
            self.assertEqual(store.select(first)['api_key'], 'secret')
            self.assertEqual(create_model(store.select(first))._body([], [])['max_tokens'], 2048)
            store.save_provider({'id':provider['id'],'name':'gateway','provider':'anthropic','base_url':'https://new.example.com','api_key':''})
            self.assertEqual(store.select(second)['base_url'], 'https://new.example.com')
            store.save_provider({'id':'gateway','name':'renamed','provider':'anthropic','base_url':'https://new.example.com','api_key':''})
            self.assertEqual(store.profiles()['profiles'][0]['provider_id'], 'renamed')
            with self.assertRaises(ValueError):
                store.save_provider({'name':'renamed','provider':'anthropic','base_url':'https://example.com','api_key':'secret'})
            self.assertNotIn('api_key', store.providers()['providers'][0])
            with self.assertRaises(ValueError): store.delete_provider('renamed')
            store.change_profiles(first, delete=True)
            store.change_profiles(second, delete=True)
            store.delete_provider('renamed')
            self.assertEqual(store.providers()['providers'], [])

    def test_preferences_merge_and_validate(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / 'settings.yaml')
            store.save_ui_preferences({'theme':'dark', 'background_opacity':60})
            data = store.save_ui_preferences({'send_key':'mod-enter'})
            self.assertEqual((data['theme'],data['background_opacity'],data['send_key']), ('dark',60,'mod-enter'))
            with self.assertRaises(ValueError): store.save_ui_preferences({'background_image':'data:image/svg+xml;base64,abc'})

    def test_background_image_size_limit(self):
        with tempfile.TemporaryDirectory() as directory, patch('kkbot.plugins.settings.store.MAX_BACKGROUND_BYTES', 2):
            store = SettingsStore(Path(directory) / 'settings.yaml')
            image = 'data:image/png;base64,YWI='
            self.assertEqual(store.save_ui_preferences({'background_image': image})['background_image'], image)
            with self.assertRaisesRegex(ValueError, '20 MB'):
                store.save_ui_preferences({'background_image': 'data:image/png;base64,YWJj'})

    def test_surface_transparency_defaults_persist_and_validate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.yaml'
            (path.parent / 'ui.yaml').write_text('theme: dark\n', encoding='utf-8')
            store = SettingsStore(path)
            self.assertEqual(store.ui_preferences()['sidebar_transparency'], 50)
            values = {'sidebar_transparency': 100, 'process_transparency': 65,
                      'composer_transparency': 0, 'other_transparency': 35}
            store.save_ui_preferences(values)
            reloaded = SettingsStore(path).ui_preferences()
            self.assertEqual({key: reloaded[key] for key in values}, values)
            for invalid in (-1, 101, True, 0.5):
                with self.assertRaises(ValueError):
                    store.save_ui_preferences({'sidebar_transparency': invalid})
            self.assertEqual(store.ui_preferences()['sidebar_transparency'], 100)
            self.assertEqual(store.ui_preferences()['surface_transparency'], 50)
            store.save_ui_preferences({'surface_transparency': 70})
            self.assertEqual(SettingsStore(path).ui_preferences()['surface_transparency'], 70)
            for invalid in (-1, 101, True, 0.5):
                with self.assertRaises(ValueError):
                    store.save_ui_preferences({'surface_transparency': invalid})

    def test_surface_transparency_migrates_legacy_sidebar_value(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.yaml'
            (path.parent / 'ui.yaml').write_text('sidebar_transparency: 72\n', encoding='utf-8')
            store = SettingsStore(path)
            self.assertEqual(store.ui_preferences()['surface_transparency'], 72)
            store.save_ui_preferences({'theme': 'dark'})
            self.assertEqual(SettingsStore(path).ui_preferences()['surface_transparency'], 72)
