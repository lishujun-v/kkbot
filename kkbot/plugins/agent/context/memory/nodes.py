"""Implementation of the memory capability."""
import asyncio
from .....contracts import Result

def create_nodes(config, model):
    async def load_memory(_: dict) -> Result:
        path = config.data_dir / 'memory.md'
        text = await asyncio.to_thread(path.read_text, encoding='utf-8') if path.exists() else ''
        return Result(set={'memory': text})

    return {'load_memory': load_memory}
