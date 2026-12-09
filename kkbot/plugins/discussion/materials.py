"""Take a bounded, read-only snapshot of user-selected local sources."""
import codecs
from itertools import islice
from pathlib import Path

MAX_MATERIALS = 6
MAX_BYTES = 4096
README_NAMES = ('README.md', 'README.MD', 'README.rst', 'README.txt', 'README')


def read_text(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError('请选择普通文本文件')
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if b'\0' in raw:
        raise ValueError('目前只支持 UTF-8 文本类附件')
    try:
        decoder = codecs.getincrementaldecoder('utf-8-sig')()
        content = decoder.decode(raw[:MAX_BYTES], final=len(raw) <= MAX_BYTES)
    except UnicodeDecodeError as exc:
        raise ValueError('目前只支持 UTF-8 文本类附件') from exc
    return content, len(raw) > MAX_BYTES


def snapshot_materials(paths, workspace):
    if not isinstance(paths, list) or len(paths) > MAX_MATERIALS:
        raise ValueError(f'参考物料最多 {MAX_MATERIALS} 项')
    snapshots = []
    seen = set()
    for raw in paths:
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 4096:
            raise ValueError('参考路径无效')
        path = Path(raw.strip()).expanduser()
        if not path.is_absolute():
            path = workspace / path
        try:
            path = path.resolve(strict=True)
            if path in seen:
                continue
            seen.add(path)
            if path.is_dir():
                # Inventory only. Never walk or follow links inside a project.
                sample = list(islice(path.iterdir(), 121))
                entries = sorted(entry.name for entry in sample[:120] if not entry.name.startswith('.'))
                content = '目录条目：' + '、'.join(entries[:24])
                readme = next((path / name for name in README_NAMES if (path / name).is_file() and not (path / name).is_symlink()), None)
                truncated = len(sample) > 120 or len(entries) > 24
                if readme:
                    intro, clipped = read_text(readme)
                    content += f'\n\n{readme.name}\n{intro}'
                    truncated |= clipped
                encoded = content.encode('utf-8')
                truncated |= len(encoded) > MAX_BYTES
                content = encoded[:MAX_BYTES].decode('utf-8', errors='ignore')
                kind = 'directory'
            else:
                content, truncated = read_text(path)
                kind = 'file'
        except (OSError, RuntimeError, ValueError) as exc:
            detail = str(exc) if isinstance(exc, ValueError) else '无法读取路径'
            raise ValueError(f'{raw}：{detail}') from exc
        snapshots.append({'path': str(path), 'kind': kind, 'content': content, 'truncated': truncated})
    return snapshots
