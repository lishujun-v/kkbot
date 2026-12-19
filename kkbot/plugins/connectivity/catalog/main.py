"""Mobile resource operations gated by device permissions."""
import asyncio
import hashlib
import heapq
import os
import re
import sqlite3
import stat

from ...agent.context.memory.knowledge import MAX_CONTENT
from ...artifacts import file_version
from ...base import BuiltinPlugin
from ...materials import MATERIALS
from ...scheduler import SCHEDULER
from ..devices import DEVICES
from .schedules import schedules

CATALOG = 'mobile.catalog'
DIRECTORIES = os.open in os.supports_dir_fd and os.scandir in os.supports_fd and hasattr(os, 'O_NOFOLLOW')


def visible(name):
    return (isinstance(name, str) and name and name.isprintable() and not name.startswith('.')
            and name.casefold() != 'sessions' and '/' not in name and '\\' not in name
            and len(name.encode()) <= 255)


def version_token(version):
    return hashlib.sha256(version.encode()).hexdigest()


def directory(root, parts, after, *, folders_only=False):
    if (not DIRECTORIES or not isinstance(parts, list) or len(parts) > 32
            or not all(map(visible, parts)) or (after != '' and not visible(after))):
        raise ValueError
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child

        def entries(rows):
            for row in rows:
                if row.name <= after or not visible(row.name):
                    continue
                try:
                    info = row.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISDIR(info.st_mode) or (not folders_only and stat.S_ISREG(info.st_mode)):
                    item = dict(name=row.name, folder=stat.S_ISDIR(info.st_mode), size=info.st_size)
                    if not item['folder'] and info.st_nlink == 1:
                        item['revision'] = version_token(file_version(info))
                    yield item

        with os.scandir(fd) as rows:
            page = heapq.nsmallest(41, entries(rows), key=lambda item: item['name'])
        return dict(items=page[:40], after=page[39]['name'] if len(page) > 40 else None)
    finally:
        os.close(fd)


def knowledge(materials, msg):
    query, node, after = msg.get('query', ''), msg.get('node'), msg.get('after', 0)
    if (not isinstance(query, str) or len(query) > 128 or type(after) is not int
            or (node is not None and type(node) is not int)):
        raise ValueError
    data = materials.read(None, dict(query=query, after=after), node)
    items = []
    for row in data['entries']:
        item = dict(node=row['id'], preview=row['preview'], category=row['category'][:80],
                    project=row['project'][:80])
        if node is not None:
            item.update(relation=row['relation'][:80], outgoing=row['source_id'] == node)
        items.append(item)
    result = dict(items=items, after=data['next_after'])
    if node is not None:
        detail = data['node']
        content = detail['content']
        result.update(content=content[:8000], truncated=len(content) > 8000,
                      category=detail['category'][:80], project=detail['project'][:80],
                      source='iPhone' if detail['source'] == 'iPhone' else '')
    return result


class CatalogPlugin(BuiltinPlugin):
    name = 'mobile-catalog'
    requires = (DEVICES, MATERIALS, SCHEDULER)
    provides = (CATALOG,)

    def __init__(self, config, *, workspace, sessions=None):
        super().__init__(config)
        self.workspace = workspace
        self.sessions = sessions

    def setup(self, ctx):
        self.devices = ctx.get(DEVICES)
        self.materials = ctx.get(MATERIALS)
        self.scheduler = ctx.get(SCHEDULER)
        ctx.provide(CATALOG, self)

    async def request(self, key, msg):
        rid, op = msg.get('id'), msg.get('op')
        if not isinstance(rid, str) or not re.fullmatch('[0-9a-f]{32}', rid):
            raise ValueError
        reply = dict(type='catalog', id=rid)
        if op == 'knowledge_import':
            grant = self.devices.grant(key)
            content = msg.get('content')
            if (grant and grant['knowledge_import'] and set(msg) == {'type', 'id', 'op', 'content'}
                    and isinstance(content, str) and 1 <= len(content.strip()) <= MAX_CONTENT
                    and '\0' not in content):
                try:
                    result = await asyncio.to_thread(self.materials.import_note, content.strip())
                    return dict(reply, node=result['node_id'], created=result['changed'])
                except (OSError, ValueError, sqlite3.Error):
                    pass
            return dict(reply, error=True)
        if op == 'schedules':
            grant = self.devices.grant(key)
            if grant and grant['schedules']:
                try:
                    return dict(reply, **schedules(self.scheduler, msg))
                except (KeyError, ValueError, TypeError, OverflowError, sqlite3.Error):
                    pass
            return dict(reply, error=True)
        if op == 'tasks':
            grant = self.devices.grant(key)
            if grant and grant['tasks'] and self.sessions is not None and set(msg) <= {'type', 'id', 'op'}:
                return dict(reply, **self.sessions.task_overview())
            return dict(reply, error=True)

        def allowed():
            grant = self.devices.grant(key)
            return grant and op in ('knowledge', 'directory') and grant[op]

        if allowed():
            try:
                if op == 'knowledge':
                    page = await asyncio.to_thread(knowledge, self.materials, msg)
                else:
                    page = await asyncio.to_thread(directory, self.workspace, msg.get('parts', []),
                                                   msg.get('after', ''))
                if allowed():
                    return dict(reply, **page)
            except (OSError, KeyError, ValueError, TypeError, sqlite3.Error):
                pass
        return dict(reply, error=True)
