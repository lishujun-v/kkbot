"""One bounded transfer per authenticated peer. Only relative visible names under the authorized workspace."""
import asyncio
import base64
import hashlib
import os
import re
import uuid
from pathlib import Path
from urllib.parse import unquote

from ..catalog import DIRECTORIES, version_token, visible

LIMIT = 10 * 1024 * 1024
CHUNK = 24 * 1024
LINK = re.compile(r'\]\(\s*(?:<([^>\r\n]+)>|([^\s)]+))\s*\)')


def store(workspace, name, data):
    root = workspace / 'uploads'
    root.mkdir(mode=0o700, exist_ok=True)
    if root.resolve() != root:
        raise ValueError
    directory = root / uuid.uuid4().hex
    directory.mkdir(mode=0o700)
    path = directory / name
    try:
        with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), 'wb') as out:
            out.write(data)
    except OSError:
        path.unlink(missing_ok=True)
        directory.rmdir()
        raise
    return path


class Transfers:
    def __init__(self, devices, key, access, artifacts):
        self.devices, self.key = devices, key
        self.access, self.artifacts = access, artifacts
        self.upload = self.download = None
        self.workspace_download = False

    def workspace_allowed(self):
        grant = self.devices.grant(self.key)
        return DIRECTORIES and grant and grant['directory'] and grant['workspace_read']

    def describe(self, items, workspace):
        rows = []
        for key, (root, item) in items.items():
            path = item['path']
            row = dict(file=key, name=path, size=item['size'])
            rows.append(row)
            try:
                current = self.artifacts.current_record(root, path)
            except OSError:
                row['status'] = 'missing'
                continue
            if current['version'] != item['version']:
                row['status'] = 'changed'
                if workspace and root.is_relative_to(workspace):
                    parts = list((root / path).relative_to(workspace).parts)
                    if len(parts) <= 33 and all(map(visible, parts)):
                        row.update(parts=parts, size=current['size'], revision=version_token(current['version']))
        return rows

    def current(self, root, parts, revision):
        if not isinstance(parts, list) or not 1 <= len(parts) <= 33 or not all(map(visible, parts)):
            raise ValueError
        item = self.artifacts.current_record(root, '/'.join(parts))
        if version_token(item['version']) != revision:
            raise FileNotFoundError
        return item

    def allowed(self):
        grant = self.devices.grant(self.key)
        return grant and grant['files']

    async def deliveries(self, message):
        row = self.devices.submission(self.key, message) if isinstance(message, str) else None
        if not row:
            raise ValueError
        pair = row['session'], row['run']
        sessions = self.access.sessions
        run = (await sessions.run_summaries([pair], details=True))[row['run']]
        links = {unquote(a or b).removeprefix('./') for event in run['events']
                 if event['type'] == 'response' for a, b in LINK.findall(event['text'] or '')}
        if not links:
            return {}
        try:
            directory, records = sessions.workspace_files(*pair)
        except KeyError:
            return {}
        if not directory or str(self.access.resolve_workspace(directory)) != directory:
            raise ValueError
        return {hashlib.sha256(path.encode()).hexdigest(): (Path(directory), item)
                for path, item in records.items() if path in links and len(path) <= 1024}

    def read(self, root, item):
        with self.artifacts.open_file(root, item) as (stream, size):
            if size > LIMIT:
                raise ValueError
            data = stream.read(size)
            if (len(data) != size or
                    self.artifacts.current_record(root, item['path'])['version'] != item['version']):
                raise FileNotFoundError
            if size != item['size']:
                raise ValueError
            return data, hashlib.sha256(data).hexdigest()

    async def request(self, msg):
        rid = msg.get('id')
        if not isinstance(rid, str) or not re.fullmatch('[a-f0-9]{32}', rid):
            raise ValueError
        try:
            if not self.allowed():
                raise ValueError
            workspace = msg.get('op') == 'workspace' or (msg.get('op') == 'get' and self.workspace_download)
            if workspace and not self.workspace_allowed():
                raise PermissionError
            result = await self.handle(msg)
            if not self.allowed() or (workspace and not self.workspace_allowed()):
                raise ValueError
            return dict(type='file', id=rid, **result)
        except (KeyError, TypeError, ValueError, OSError) as error:
            self.upload = self.download = None
            reason = 'changed' if isinstance(error, FileNotFoundError) else 'unavailable'
            return dict(type='file', id=rid, error=True, reason=reason)

    async def handle(self, msg):
        op = msg['op']
        if op == 'begin':
            name, size = msg['name'], msg['size']
            if (not isinstance(name, str) or not re.fullmatch(r'[\w ().+\-]+', name)
                    or name.startswith('.') or name.endswith((' ', '.')) or len(name.encode()) > 200
                    or type(size) is not int or not 0 < size <= LIMIT):
                raise ValueError
            self.download = None
            self.upload = (name, size, bytearray())
            return {}
        if op == 'put':
            _, size, data = self.upload
            part = base64.b64decode(msg['data'], validate=True)
            if type(msg['offset']) is not int or msg['offset'] != len(data) or not 0 < len(part) <= CHUNK or len(data) + len(part) > size:
                raise ValueError
            data.extend(part)
            return dict(offset=len(data))
        if op == 'list':
            items = await self.deliveries(msg['message'])
            workspace = self.access.resolve_workspace(None) if self.workspace_allowed() else None
            return dict(items=await asyncio.to_thread(self.describe, items, workspace))
        if op in ('open', 'workspace'):
            self.workspace_download = op == 'workspace'
            if self.workspace_download:
                root = self.access.resolve_workspace(None)
                item = await asyncio.to_thread(self.current, root, msg['parts'], msg['revision'])
            else:
                root, item = (await self.deliveries(msg['message']))[msg['file']]
            data, digest = await asyncio.to_thread(self.read, root, item)
            self.upload = None
            self.download = data
            return dict(size=len(data), digest=digest)
        if op == 'get':
            offset = msg['offset']
            if type(offset) is not int or not 0 <= offset < len(self.download):
                raise ValueError
            return dict(data=base64.b64encode(self.download[offset:offset+CHUNK]).decode())
        if op == 'clear':
            self.upload = self.download = None
            return {}
        raise ValueError

    async def consume(self, digest):
        if not self.allowed() or not self.upload:
            raise ValueError
        name, size, data = self.upload
        self.upload = None
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError
        return await asyncio.to_thread(store, self.access.resolve_workspace(None), name, data)
