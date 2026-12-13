"""Register KKApps authoring references and package publishing."""
import asyncio
from functools import partial

from ...agent.context.skills import PROJECT_SKILLS
from ...agent.environment import ENVIRONMENT
from .publish import publish_app
from ...base import BuiltinPlugin

_GUIDES = {
    'manifest': 'manifest.md',
    'verification': 'verification.md',
}


class AppAuthoringPlugin(BuiltinPlugin):
    name = 'kkapps-authoring'
    requires = ('tool.registry', ENVIRONMENT)

    def setup(self, ctx):
        references = PROJECT_SKILLS / 'create_app' / 'references'

        async def read_app_guide(topic):
            filename = _GUIDES.get(topic)
            if filename is None:
                return {'error': 'Unknown app guide'}
            reference = references / filename
            content = await asyncio.to_thread(reference.read_text, encoding='utf-8')
            return {'topic': topic, 'content': content}

        ctx.effect(ctx.get('tool.registry').register(
            'read_app_guide',
            'Read one create_app reference after loading the skill. Choose manifest for package format, '
            'and verification for browser testing and installation.',
            {'type': 'object', 'properties': {'topic': {'type': 'string', 'enum': list(_GUIDES)}},
             'required': ['topic'], 'additionalProperties': False},
            read_app_guide, parallel_safe=True,
        ))

        config, _ = ctx.get(ENVIRONMENT)
        if config.apps_directory is not None:
            guidance = ('For a request to create or update a KKApps app, read the create_app skill first; '
                        'publish the validated package to KKApps and test the installed app with browser_use (mode=kkapps).')
            if config.controls:
                ctx.on('task_mode.guidance', lambda mode: guidance if mode in ('general', 'code') else '')
            elif config.task_mode in ('general', 'code'):
                ctx.on('context.guidance', lambda _state: guidance)
            ctx.effect(ctx.get('tool.registry').register(
                'publish_app', 'Validate and install a workspace app package into the live KKApps catalog. '
                'Use after building and validating the package. replace=true updates the same app only '
                'when the user asked to update it, and retains a backup. Then verify using browser_use (mode=kkapps).',
                {'type': 'object', 'properties': {
                    'path': {'type': 'string', 'minLength': 1},
                    'replace': {'type': 'boolean'},
                }, 'required': ['path'], 'additionalProperties': False},
                partial(publish_app, config),
            ))
