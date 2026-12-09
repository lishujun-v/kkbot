"""Bounded ripgrep-backed workspace file and text search."""
import asyncio
import shutil

from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT

MAX_OUTPUT = 64 * 1024


async def _rg(root, args, glob):
    executable = shutil.which('rg')
    if not executable:
        return {'error': 'ripgrep (rg) is not installed or not on PATH'}
    process = await asyncio.create_subprocess_exec(executable, '--no-config', '--no-follow', '--glob', glob,
        '--glob', '!sessions/**', '--glob', '!**/.git/**', '--glob', '!**/.venv/**', *args, cwd=root,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    async def collect():
        output = bytearray()
        truncated = False
        while True:
            block = await process.stdout.read(8192)
            if not block:
                break
            output.extend(block)
            if len(output) > MAX_OUTPUT:
                truncated = True
                process.kill()
                break
        error = await process.stderr.read(4096)
        await process.wait()
        return bytes(output[:MAX_OUTPUT]), error, truncated
    try:
        stdout, stderr, truncated = await asyncio.wait_for(collect(), timeout=15)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        if process.returncode is None:
            process.kill()
        await process.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        return {'error': 'Workspace search timed out after 15 seconds'}
    if process.returncode not in (0, 1) and not truncated:
        return {'error': stderr.decode('utf-8', 'replace')[:1000] or 'Workspace search failed'}
    return {'output': stdout.decode('utf-8', 'replace'), 'truncated': truncated}


class WorkspaceSearchPlugin(BuiltinPlugin):
    name = 'workspace-search'
    inject = ('tool.registry', ENVIRONMENT)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        registry = ctx.get('tool.registry')

        async def find_files(pattern):
            return await _rg(config.workdir, ['--files'], pattern)

        async def grep(pattern, glob='*', literal=True):
            args = ['--line-number', '--no-heading', '--color', 'never', '--max-filesize', '1M', '--max-count', '100']
            if literal:
                args.append('--fixed-strings')
            return await _rg(config.workdir, [*args, '--', pattern, '.'], glob)

        string = {'type': 'string', 'minLength': 1, 'maxLength': 500}
        for name, description, props, required, handler in [
            ('find_files', 'Find files in the workspace using a glob pattern.', {'pattern': string}, ['pattern'], find_files),
            ('grep', 'Search workspace file contents; returns paths, line numbers and matching text.', {'pattern': string, 'glob': string, 'literal': {'type': 'boolean'}}, ['pattern'], grep),
        ]:
            ctx.effect(registry.register(name, description, {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': False},
                                         handler, parallel_safe=True))
