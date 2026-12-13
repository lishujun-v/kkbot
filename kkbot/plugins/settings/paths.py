"""Locations and first-run initialization for user-owned kkbot data."""
from __future__ import annotations

import os
import shutil

from ...config_io import read_mapping, yaml_text
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @classmethod
    def default(cls) -> AppPaths:
        if preview := os.environ.get('KKBOT_EVOLUTION_PREVIEW_ROOT'):
            return cls(Path(preview))
        return cls(Path.home() / '.kkbot')

    @property
    def data(self) -> Path:
        return self.root / 'data'

    @property
    def workspace(self) -> Path:
        return self.root / 'workspace'

    @property
    def apps(self) -> Path:
        return self.root / 'apps'

    @property
    def settings(self) -> Path:
        return self.root / 'settings.yaml'

    @property
    def plugins(self) -> Path:
        return self.root / 'plugins.yaml'


def _write_new(path: Path, content: bytes, mode: int = 0o600) -> None:
    """Create a file exclusively; never replace a user's existing file."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    except FileExistsError:
        return
    with os.fdopen(fd, 'wb') as stream:
        stream.write(content)


def initialize(paths: AppPaths | None = None, *, legacy_data: Path | None = None) -> AppPaths:
    paths = paths or AppPaths.default()
    try:
        paths.root.mkdir(mode=0o700, parents=True)
        first_run = True
    except FileExistsError:
        if not paths.root.is_dir():
            raise
        first_run = False
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.workspace.mkdir(parents=True, exist_ok=True)
    (paths.data / 'skills').mkdir(parents=True, exist_ok=True)

    # Previous releases kept user data in the source tree. Import it only on
    # first creation and leave the originals untouched.
    if first_run:
        old = legacy_data if legacy_data is not None else Path(__file__).resolve().parents[3] / 'data'
        for source, destination in ((old / 'system_prompt.md', paths.data / 'system_prompt.md'),
                                    (old / 'system_prompt.txt', paths.data / 'system_prompt.md'),
                                    (old / 'memory.md', paths.data / 'memory.md')):
            if source.is_file():
                _write_new(destination, source.read_bytes())
        if legacy_data is not None and (old / 'skills').is_dir():
            shutil.copytree(old / 'skills', paths.data / 'skills', dirs_exist_ok=True)

    # Existing installations may already contain a customized TXT prompt.
    legacy_prompt = paths.data / 'system_prompt.txt'
    if legacy_prompt.is_file() and not (paths.data / 'system_prompt.md').exists():
        _write_new(paths.data / 'system_prompt.md', legacy_prompt.read_bytes())
    if not paths.plugins.exists():
        old_plugins = paths.root / 'plugins.toml'
        registry = (yaml_text(read_mapping(old_plugins)).encode() if old_plugins.exists()
                    else files('kkbot').joinpath('plugins.yaml').read_bytes())
        _write_new(paths.plugins, registry)
    _write_new(paths.data / 'system_prompt.md',
               files('kkbot.plugins.agent.context.prompt').joinpath('system_prompt.md').read_bytes())
    return paths
