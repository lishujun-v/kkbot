import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path

from kkbot.plugins.server.directories import create_directory, list_directories


class DirectoryPickerTest(unittest.TestCase):
    def test_browse_only_visible_directories_sorted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('Zoo', 'alpha', '.hidden'):
                (root / name).mkdir()
            (root / 'file.txt').write_text('test')
            result = list_directories(str(root))
            self.assertEqual([entry['name'] for entry in result['directories']], ['alpha', 'Zoo'])
            self.assertEqual([entry['name'] for entry in list_directories(str(root), True)['directories']], ['.hidden', 'alpha', 'Zoo'])
            self.assertEqual(result['path'], str(root.resolve()))
            self.assertEqual(result['parent'], str(root.resolve().parent))

    def test_invalid_directory(self):
        with self.assertRaises(ValueError):
            list_directories('relative/path')
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'file'
            file.touch()
            with self.assertRaises(ValueError):
                list_directories(str(file))
            with self.assertRaises(OSError):
                list_directories(str(file / 'missing'))

    def test_create_directory_and_reject_invalid_or_duplicate_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = create_directory(tmp, '我的项目')
            self.assertTrue(Path(result['path']).is_dir())
            for name in ('我的项目', '', ' ', '.', '..', '../outside', 'a/b', ' name', 'name ', 'bad\0name'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    create_directory(tmp, name)
            with self.assertRaises(ValueError):
                create_directory('relative', 'name')
            with patch('pathlib.Path.mkdir', side_effect=PermissionError('权限不足')):
                with self.assertRaises(PermissionError):
                    create_directory(tmp, 'blocked')
