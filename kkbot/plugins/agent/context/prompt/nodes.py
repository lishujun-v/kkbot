"""Implementation of the prompt capability."""
import asyncio
import json
from importlib.resources import files

from .....contracts import Result


def _load_prompt(path):
    base = path.read_text(encoding='utf-8') if path.exists() else 'You are kkbot, a helpful personal assistant.'
    resources = files(__package__)
    guidance = [resources.joinpath(name).read_text(encoding='utf-8').strip()
                for name in ('tool_planning.md', 'delivery.md')]
    knowledge = resources.joinpath('self_knowledge.md').read_text(encoding='utf-8').strip()
    return '\n\n'.join([base.rstrip(), *guidance]), knowledge


def create_nodes(config, model):
    async def load_prompt(_: dict) -> Result:
        path = config.data_dir / 'system_prompt.md'
        text, knowledge = await asyncio.to_thread(_load_prompt, path)
        runtime = {
            '当前任务工作目录': str(config.workdir),
            '提示词与记忆所在的数据目录': str(config.data_dir),
            '任务轨迹目录': str((config.trace_dir or config.workdir) / 'sessions'),
        }
        if config.web_shell and not getattr(config, 'controls', None):
            runtime['当前 工具执行模式'] = {'safe': '安全', 'ask': '授权', 'auto': '自动'}.get(
                config.execution_mode, config.execution_mode)
        context = f'{knowledge}\n\n本次运行信息（数据）\n{json.dumps(runtime, ensure_ascii=False, indent=2)}'
        return Result(set={'system_prompt': text, 'self_context_text': context})

    return {'load_prompt': load_prompt}
