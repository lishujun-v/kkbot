"""Markdown storage for the user profile and dispatch for the memory tool."""
import fcntl
import os
import tempfile

from .knowledge import maintain_knowledge

LIMITS = {'user': 1375}


def read_text(path, limit=-1):
    try:
        with path.open(encoding='utf-8') as stream:
            return stream.read(limit)
    except FileNotFoundError:
        return ''


def _excerpt(text, limit):
    if len(text) <= limit:
        return text
    prefix = text[:limit]
    return prefix[:prefix.rfind('\n') + 1] + '[Memory preview truncated]'


def user_snapshot(directory):
    limit = LIMITS['user']
    return _excerpt(read_text(directory / 'USER.md', limit + 1), limit)


def _bullet(content):
    content = content.strip()
    if not content or content.splitlines() != [content] or '\x00' in content:
        raise ValueError('A memory entry must be a single non-empty line.')
    return '- ' + content


def _edit(text, action, content, old_text):
    lines = text.splitlines(keepends=True)
    if action == 'add':
        bullet = _bullet(content)
        if bullet in text.splitlines():
            return text
        separator = '\n' if text and not text.endswith('\n') else ''
        return text + separator + bullet + '\n'

    old_bullet = _bullet(old_text)
    matches = [index for index, line in enumerate(lines) if line.rstrip('\n') == old_bullet]
    if len(matches) != 1:
        raise ValueError('Expected one exact matching bullet. List the current memory and retry.')
    index = matches[0]
    if action == 'remove':
        del lines[index]
    else:
        bullet = _bullet(content)
        if bullet != old_bullet and bullet in text.splitlines():
            raise ValueError('The replacement already exists. Remove the obsolete entry instead.')
        lines[index] = bullet + ('\n' if lines[index].endswith('\n') else '')
    return ''.join(lines)


def _write(path, text):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.memory-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _maintain_user(directory, action, *, content=None, old_text=None):
    target = 'user'
    path = directory / 'USER.md'
    limit = LIMITS['user']
    if action == 'list':
        return {'target': target, 'markdown': user_snapshot(directory), 'limit': limit}

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Lock the directory inode, which stays stable when the Markdown file is replaced.
    lock = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_symlink():
            raise ValueError('Memory writes require a regular Markdown file.')
        original = read_text(path)
        updated = _edit(original, action, content, old_text)
        if updated != original:
            if len(updated) > limit and len(updated) >= len(original):
                raise ValueError(f'Memory is full ({limit} characters). Shorten or remove entries first.')
            _write(path, updated)
        return {'target': target, 'action': action, 'changed': updated != original,
                'characters': len(updated), 'limit': limit}
    finally:
        os.close(lock)


def maintain(directory, target, action, **args):
    if target == 'user':
        return _maintain_user(directory, action, **args)
    if target == 'knowledge':
        return maintain_knowledge(directory, action, **args)
    raise ValueError(f'Unknown memory target: {target}')
