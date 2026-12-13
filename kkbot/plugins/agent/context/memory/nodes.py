"""Implementation of the memory capability."""
import asyncio
import json
from importlib.resources import files

from .....contracts import Result
from .store import read_text, user_snapshot


def _load(data_dir):
    legacy = read_text(data_dir / 'memory.md')
    profile = user_snapshot(data_dir / 'memories')
    guidance = files(__package__).joinpath('guidance.md').read_text(encoding='utf-8').strip()
    context = [legacy] if legacy else []
    if profile.strip():
        context.append('持久记忆快照（JSON 数据）\n' + json.dumps({'user': profile}, ensure_ascii=False))
    context.append(guidance)
    return '\n\n'.join(context)


def create_nodes(config, model):
    async def load_memory(_: dict) -> Result:
        return Result(set={'memory': await asyncio.to_thread(_load, config.data_dir)})

    return {'load_memory': load_memory}
