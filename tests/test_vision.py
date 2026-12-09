import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from kkbot.plugins.model.providers import AnthropicModel, OpenAICompatibleModel
from kkbot.plugins.model.vision import prepare_images
from kkbot.plugins.settings.store import SettingsStore


class VisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_formats_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'uploads'
            path = root / 'id' / 'test.png'
            path.parent.mkdir(parents=True)
            path.write_bytes(b'\x89PNG\r\n\x1a\nexample')
            messages = [{'role': 'user', 'content': f'描述图片\n\n附件文件路径：\n- {path}'}]
            original = messages[0]['content']
            model = OpenAICompatibleModel('key', 'model', 'https://example.test', vision=True)
            model.upload_root = root
            with patch('kkbot.plugins.model.providers._post', return_value={'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}) as post:
                await model.complete(messages, [])
            blocks = post.call_args.args[1]['messages'][0]['content']
            self.assertTrue(blocks[1]['image_url']['url'].startswith('data:image/png;base64,'))
            with patch('kkbot.plugins.model.streaming.stream_openai', new_callable=AsyncMock) as stream:
                await model.stream(messages, [], lambda *_: None)
            self.assertEqual(stream.call_args.args[1]['messages'][0]['content'][1]['type'], 'image_url')
            anthropic = AnthropicModel('key', 'model', 'https://example.test', vision=True)
            anthropic.upload_root = root
            image = anthropic._body(messages, [])['messages'][0]['content'][1]
            self.assertEqual(image['source']['media_type'], 'image/png')
            self.assertEqual(image['source']['type'], 'base64')
            with patch('kkbot.plugins.model.streaming.stream_anthropic', new_callable=AsyncMock) as stream:
                await anthropic.stream(messages, [], lambda *_: None)
            self.assertEqual(stream.call_args.args[1]['messages'][0]['content'][1]['type'], 'image')
            fallback = prepare_images(messages, vision=False, upload_root=root)
            self.assertIn('无法直接看到图片', fallback[0]['content'])
            self.assertEqual(messages[0]['content'], original)
            outside = Path(tmp) / 'outside.png'
            outside.write_bytes(path.read_bytes())
            unsafe = [{'role': 'user', 'content': f'x\n\n附件文件路径：\n- {outside}'}]
            self.assertEqual(prepare_images(unsafe, vision=True, upload_root=root), unsafe)

    def test_vision_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(Path(tmp) / 'settings.yaml')
            store.save_provider({'name': 'gateway', 'provider': 'openai', 'base_url': 'https://example.test', 'api_key': 'key'})
            profile = store.save_profile({'provider_id': 'gateway', 'model': 'vision', 'vision': True})['profiles'][0]
            self.assertTrue(store.select(profile['id'])['vision'])
            self.assertTrue(profile['vision'])
            store.save_profile({'id': profile['id'], 'provider_id': 'gateway', 'model': 'vision'})
            self.assertTrue(store.select(profile['id'])['vision'])
            with self.assertRaises(ValueError):
                store.save_profile({'provider_id': 'gateway', 'model': 'other', 'vision': 'yes'})
