import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from kkbot.plugins.server.uploads import save_attachment


class AttachmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_upload_persists_file_in_workspace(self):
        with tempfile.TemporaryDirectory() as root:
            part = AsyncMock()
            part.name = 'file'
            part.filename = 'note.txt'
            part.read_chunk.side_effect = [b'hello', b'']
            reader = AsyncMock()
            reader.next.side_effect = [part, None]
            request = AsyncMock()
            request.multipart.return_value = reader
            response = await save_attachment(request, Path(root))
            self.assertEqual(response.status, 201)
            result = json.loads(response.body)
            path = Path(result['path'])
            self.assertTrue(path.is_relative_to(Path(root) / 'uploads'))
            self.assertEqual(path.read_bytes(), b'hello')
            self.assertEqual(result['name'], 'note.txt')
