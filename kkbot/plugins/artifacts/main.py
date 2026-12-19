"""Record workspace file changes independently of the tools used in a turn."""
import asyncio
import os
import stat
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path, PurePosixPath

from ..base import BuiltinPlugin
from .diff import MAX_EVENT_DIFF_BYTES, MAX_FILE_BYTES, MAX_SNAPSHOT_BYTES, diff_lines, read_text

MAX_CHANGES = 200
MAX_ENTRIES = 30000
SCAN_SECONDS = 1.5
CAPTURE_SECONDS = 1.5
MAX_DEPTH = 32
SKIP_DIRECTORIES = {'node_modules', '__pycache__'}
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class ScanLimit(Exception):
    pass


def file_version(info):
    return ':'.join(str(value) for value in (
        info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))


class WorkspaceArtifacts:
    def __init__(self, workspace):
        root = Path(workspace).resolve()
        self.private = {root / 'sessions', root / 'uploads'}

    def _visible(self, path):
        for part in path.parts:
            if part.startswith('.') or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
                                            for char in part):
                return False
        return True

    @contextmanager
    def _directory(self, path):
        # Start at the filesystem root so replacing any ancestor with a symlink
        # cannot redirect traversal outside the selected workdir.
        fd = os.open(path.anchor, DIR_FLAGS)
        try:
            for part in path.parts[1:]:
                child = os.open(part, DIR_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            yield fd
        finally:
            os.close(fd)

    def snapshot(self, workdir):
        files = {}
        deadline = time.monotonic() + SCAN_SECONDS
        remaining = MAX_ENTRIES

        def visit(fd, directory, depth):
            nonlocal remaining
            with os.scandir(fd) as entries:
                for entry in entries:
                    remaining -= 1
                    if remaining < 0 or time.monotonic() > deadline:
                        raise ScanLimit
                    path = directory / entry.name
                    if not self._visible(PurePosixPath(entry.name)) or workdir / path in self.private:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(info.st_mode) and entry.name not in SKIP_DIRECTORIES:
                            if depth >= MAX_DEPTH:
                                raise ScanLimit
                            child = os.open(entry.name, DIR_FLAGS, dir_fd=fd)
                            try:
                                visit(child, path, depth + 1)
                            finally:
                                os.close(child)
                        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                            name = path.as_posix()
                            if len(name) <= 1024:
                                files[name] = (file_version(info), info.st_size)
                    except FileNotFoundError:
                        continue

        if any(workdir.is_relative_to(path) for path in self.private):
            return {}
        try:
            with self._directory(workdir) as fd:
                visit(fd, PurePosixPath(), 0)
        except (OSError, ScanLimit):
            return None
        return files

    def _read_diff_text(self, workdir, path, version):
        try:
            with self.open_file(workdir, {'path': path, 'version': version}) as (stream, _):
                result = read_text(stream)
                if file_version(os.fstat(stream.fileno())) == version:
                    return result
        except OSError:
            pass
        return None, 'read'

    def _capture(self, workdir, before):
        texts = {}
        remaining = MAX_SNAPSHOT_BYTES
        deadline = time.monotonic() + CAPTURE_SECONDS
        # Capture smaller files first so directory order and large assets
        # don't prevent changes to typical source files from being shown.
        for path, (version, size) in sorted(before.items(), key=lambda item: (item[1][1], item[0])):
            if size > min(remaining, MAX_FILE_BYTES) or time.monotonic() > deadline:
                break
            text, reason = self._read_diff_text(workdir, path, version)
            texts[path] = text, reason
            if text is not None:
                remaining -= max(size, 1)
        return texts

    def _baseline(self, workdir, include_diffs):
        before = self.snapshot(workdir)
        return before, self._capture(workdir, before) if include_diffs and before is not None else None

    def _file_diff(self, workdir, change, before, texts, budget):
        path = change['path']
        old, reason = '', None
        if path in before:
            if before[path][1] > MAX_FILE_BYTES:
                reason = 'file_size'
            else:
                old, reason = texts.get(path, (None, 'baseline_budget'))
        new = ''
        if not reason and change['change'] != 'deleted':
            if change['size'] > MAX_FILE_BYTES:
                reason = 'file_size'
            elif not budget:
                reason = 'output_budget'
            else:
                new, reason = self._read_diff_text(workdir, path, change['version'])
        if reason:
            return {'diff_status': 'unavailable', 'diff_reason': reason}, 0
        return diff_lines(old, new, budget)

    def _changes(self, workdir, before, texts):
        after = self.snapshot(workdir) if before is not None else None
        if after is None:
            return [], True
        paths = [path for path in sorted(before.keys() | after.keys()) if before.get(path) != after.get(path)]
        changes = []
        budget = MAX_EVENT_DIFF_BYTES
        for path in paths[:MAX_CHANGES]:
            change = {'path': path, 'change': 'deleted'}
            if path in after:
                version, size = after[path]
                change.update(change='modified' if path in before else 'added', size=size, version=version)
            if texts is not None:
                patch, used = self._file_diff(workdir, change, before, texts, budget)
                change.update(patch)
                budget -= used
            changes.append(change)
        return changes, len(paths) > MAX_CHANGES

    @asynccontextmanager
    async def track(self, workdir, emit, *, include_diffs=False):
        before, texts = await asyncio.to_thread(self._baseline, workdir, include_diffs)
        try:
            yield
        finally:
            changes, incomplete = await asyncio.to_thread(self._changes, workdir, before, texts)
            if changes or incomplete:
                event = {'type': 'workspace_files', 'workdir': str(workdir), 'files': changes, 'incomplete': incomplete}
                if include_diffs:
                    event['diffs'] = True
                emit(event)

    @staticmethod
    @contextmanager
    def _open_record(parent, name, version):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or file_version(info) != version:
                raise FileNotFoundError
            yield stream, info.st_size

    def _target(self, workdir, path):
        relative = PurePosixPath(path)
        target = workdir / relative
        if (relative.is_absolute() or not relative.parts or not self._visible(relative)
                or any(parent in SKIP_DIRECTORIES for parent in relative.parts[:-1])
                or any(target.is_relative_to(path) for path in self.private)):
            raise FileNotFoundError
        return target

    def current_record(self, workdir, path):
        target = self._target(workdir, path)
        with self._directory(target.parent) as parent:
            info = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise FileNotFoundError
            return dict(path=path, size=info.st_size, version=file_version(info))

    @contextmanager
    def open_file(self, workdir, record):
        target = self._target(workdir, record['path'])
        with self._directory(target.parent) as parent:
            with self._open_record(parent, target.name, record.get('version')) as opened:
                yield opened


class ArtifactsPlugin(BuiltinPlugin):
    name = 'artifacts'
    provides = ('workspace.artifacts',)

    def __init__(self, config, *, workspace):
        super().__init__(config)
        self.workspace = workspace

    def setup(self, ctx):
        ctx.provide('workspace.artifacts', WorkspaceArtifacts(self.workspace))
