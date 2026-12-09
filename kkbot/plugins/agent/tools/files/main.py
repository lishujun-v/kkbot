"""Read regular UTF-8 workspace files, without following symlinks."""
import asyncio
import codecs
import os
import stat
from pathlib import Path

from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT


def _read(root, path):
    path = Path(path)
    if path.is_absolute() or not path.parts or '..' in path.parts or path.parts[0].casefold() == 'sessions':
        raise ValueError('Choose a relative workspace file outside sessions/')
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError('Expected a regular file')
        with os.fdopen(fd, 'rb') as stream:
            data = stream.read(16385)
            truncated = len(data) > 16384
            text = codecs.getincrementaldecoder('utf-8')().decode(data[:16384], final=not truncated)
            return {'text': text, 'truncated': truncated}
    finally:
        os.close(directory)


class WorkspaceFilesPlugin(BuiltinPlugin):
    name = 'workspace-files'
    inject = ('tool.registry', ENVIRONMENT)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)

        async def read_file(path):
            return await asyncio.to_thread(_read, config.workdir, path)

        unregister = ctx.get('tool.registry').register('read_file', 'Read up to 16 KiB of a UTF-8 workspace file.',
            {'type': 'object', 'properties': {'path': {'type': 'string', 'minLength': 1}},
             'required': ['path'], 'additionalProperties': False}, read_file, parallel_safe=True)
        ctx.effect(unregister)
