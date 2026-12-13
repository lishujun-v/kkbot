"""Register Skill discovery and progressive reads in the task runtime."""
import asyncio
from dataclasses import replace

from .....contracts import Result
from ....base import BuiltinPlugin, ScaffoldPlugin
from ...environment import ENVIRONMENT
from ...task_modes import current_task_mode
from .nodes import MODE_LABELS, skill_catalog

SKILLS_NODE = 'node.skills'


class SkillsPlugin(BuiltinPlugin):
    name = 'skills'
    requires = (ENVIRONMENT, 'tool.registry')
    provides = (SKILLS_NODE,)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        registry = ctx.get('tool.registry')
        catalogs = {}
        catalog_lock = asyncio.Lock()

        async def current_catalog(mode):
            async with catalog_lock:
                if mode not in catalogs:
                    sources = await ctx.serial('skills.sources')
                    contributed = {name: path for source in sources for name, path in source.items()}
                    catalogs[mode] = await asyncio.to_thread(skill_catalog, replace(config, task_mode=mode), contributed)
                return catalogs[mode]

        async def list_skills():
            mode = current_task_mode(config)
            available = await current_catalog(mode)
            return {'mode': mode, 'label': MODE_LABELS[mode],
                    'skills': [skill.definition() for skill in available.values()]}

        async def read_skill(name):
            mode = current_task_mode(config)
            available = await current_catalog(mode)
            skill = available.get(name)
            if skill is None:
                return {'error': 'Skill is not available in the current task mode'}
            try:
                content = await asyncio.to_thread(skill.path.read_text, encoding='utf-8')
            except (OSError, UnicodeError):
                return {'error': 'Skill instructions are unavailable; start a new task to refresh the catalog'}
            return {**skill.definition(), 'content': content, 'base_directory': str(skill.path.parent)}

        async def load_skills(_state):
            ctx.effect(registry.register(
                'list_skills', 'List the names, descriptions and labels of skills available in the current task mode. '
                'Call to find a suitable skill or answer questions about available skills. '
                'Use read_skill with a returned name to load its instructions.',
                {'type': 'object', 'properties': {}, 'additionalProperties': False},
                list_skills, parallel_safe=True))
            ctx.effect(registry.register(
                'read_skill', 'Read the complete instructions for one skill available in the current mode. '
                'Use list_skills to discover names and descriptions.',
                {'type': 'object', 'properties': {'name': {'type': 'string'}},
                 'required': ['name'], 'additionalProperties': False}, read_skill, parallel_safe=True))
            return Result()

        ctx.on('context.guidance', lambda _state: (
            'Call list_skills to discover relevant skills for this task mode, then call read_skill '
            'with a matching name for its instructions.'
        ))
        ctx.provide(SKILLS_NODE, load_skills)


Plugin = SkillsPlugin


class SkillsServicePlugin(ScaffoldPlugin):
    """Reserved lifecycle entry for the skills capability."""
    name = 'skills'
    inject = ()
    provides = ('skills',)
