"""Validate and install a workspace app package into the live catalog."""
import asyncio
import fcntl
import os
import shutil
import tempfile
from pathlib import Path

from ...agent.environment import execution_mode
from ..catalog import directory, open_file, read_app


def _copy_file(source, parts, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open_file(source, parts) as stream, destination.open('xb') as output:
        shutil.copyfileobj(stream, output)


def _copy_web(source, target, parts=()):
    if parts:
        with directory(parts[0], parent=source) as child:
            _copy_web(child, target / parts[0], parts[1:])
        return
    with os.scandir(source) as entries:
        for entry in entries:
            if entry.name.startswith('.'):
                continue
            if entry.is_dir(follow_symlinks=False):
                _copy_web(source, target, (entry.name,))
            else:
                _copy_file(source, (entry.name,), target / entry.name)


def _check_target(target, replace):
    if target.is_symlink():
        raise ValueError('安装目标不能是符号链接')
    if target.exists() and (not replace or not target.is_dir()):
        raise ValueError('同 ID 已存在。只有在确认用户要更新此应用时才使用 replace。')


def _install(source, root, replace):
    target = root / source.name
    with directory(source) as package, directory(root) as root_fd:
        app = read_app(package, source.name)
        _check_target(target, replace)
        with tempfile.TemporaryDirectory(prefix='.stage-', dir=root) as staging:
            candidate = Path(staging) / app.id
            candidate.mkdir()
            _copy_file(package, ('app.yaml',), candidate / 'app.yaml')
            _copy_web(package, candidate, app.web_root)
            if app.icon and not candidate.joinpath(*app.icon).is_file():
                _copy_file(package, app.icon, candidate.joinpath(*app.icon))
            with directory(candidate) as staged:
                verified = read_app(staged, app.id)

            # Serialize promotion by this publisher, while copying stays off the lock.
            fcntl.flock(root_fd, fcntl.LOCK_EX)
            _check_target(target, replace)
            backup_root = None
            if target.exists():
                backup_root = Path(tempfile.mkdtemp(prefix='.backup-', dir=root))
                target.rename(backup_root / app.id)
            try:
                candidate.rename(target)
            except OSError:
                if backup_root is not None:
                    (backup_root / app.id).rename(target)
                    backup_root.rmdir()
                raise
    return {'app': verified.summary(), 'installed_path': str(target), 'route': f'/#kkapps/{app.id}',
            'backup_path': str(backup_root / app.id) if backup_root else None}


async def publish_app(config, path, replace=False):
    if execution_mode(config) == 'safe':
        return {'error': '安全模式禁止写入 KKApps 目录；请由用户切换到授权模式后重新发布'}
    workspace = config.workdir.resolve()
    relative = Path(path)
    if relative.is_absolute() or not relative.parts or '..' in relative.parts or relative.parts[0].casefold() == 'sessions':
        return {'error': '请选择工作区内的应用包相对路径'}
    source = workspace / relative
    if source.resolve() != source:
        return {'error': '应用包路径不能使用符号链接'}
    root = config.apps_directory
    if source.is_relative_to(root):
        return {'error': '请从工作区里的构建产物发布'}
    # Wait for the filesystem transaction to settle before acknowledging cancellation.
    install = asyncio.create_task(asyncio.to_thread(_install, source, root, replace))
    try:
        return await asyncio.shield(install)
    except asyncio.CancelledError:
        await asyncio.gather(install, return_exceptions=True)
        raise
