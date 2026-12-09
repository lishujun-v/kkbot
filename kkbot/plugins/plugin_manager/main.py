"""Manage registered application plugins through the Cordis lifecycle."""
import asyncio
import os
import tempfile
from importlib.resources import files

from ...config_io import read_mapping, yaml_text
from ...cordis import PluginError
from .packages import installed
from ..base import BuiltinPlugin
from ..loader import RETIRED_PLUGIN_ENTRIES, load_plugin_registry
from ..settings.paths import AppPaths


class PluginManagerPlugin(BuiltinPlugin):
    name = 'plugin-manager'
    provides = ('plugin.manager',)

    def setup(self, ctx):
        path = AppPaths.default().plugins
        builtin = read_mapping(files('kkbot').joinpath('plugins.yaml')).get('plugins', {})

        def listing():
            entries = read_mapping(path).get('plugins', {}) if path.exists() else {}
            active = {p['name']: p for p in ctx.snapshot()['plugins']}
            entries = {**{name: builtin[name] for name in active if name in builtin}, **entries}
            return [{'name': name, 'entry': item.get('entry', ''), 'builtin': name in builtin or str(item.get('entry', '')).startswith('kkbot.plugins.'),
                     'enabled': item.get('enabled', False), 'state': active.get(name, {}).get('state', 'inactive')}
                    for name, item in entries.items()
                    if isinstance(item, dict) and str(item.get('entry', '')) not in RETIRED_PLUGIN_ENTRIES] + [
                        {'name': p.name, 'entry': str(p), 'builtin': False,
                         'enabled': not (p / '.disabled').exists()} for p in installed(path.parent / 'plugins')]

        lock = asyncio.Lock()

        async def change(name, enabled):
            async with lock:
                return await change_locked(name, enabled)

        async def change_locked(name, enabled):
            if type(enabled) is not bool:
                raise ValueError('插件状态无效')
            for package in installed(path.parent / 'plugins'):
                if package.name == name:
                    marker = package / '.disabled'
                    if enabled:
                        marker.unlink(missing_ok=True)
                    else:
                        marker.touch()
                    return listing()
            data = read_mapping(path)
            entries = data.get('plugins', {})
            entry = entries.get(name)
            if not isinstance(entry, dict):
                raise ValueError('插件不存在')
            if name in builtin or str(entry.get('entry', '')).startswith('kkbot.plugins.'):
                raise ValueError('内置插件不允许在此处关闭或装载')
            if entry.get('enabled') == enabled:
                return listing()
            entry['enabled'] = enabled
            fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.plugins-', suffix='.yaml')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as file:
                    file.write(yaml_text(data))
                candidates = load_plugin_registry(temporary)
                if enabled:
                    plugin = next(p for p in candidates if p.name == name)
                    try:
                        await ctx.mount(plugin)
                        if name in ctx.pending():
                            raise PluginError('插件依赖尚未就绪')
                    except BaseException:
                        if any(p['name'] == name for p in ctx.snapshot()['plugins']):
                            await ctx.unmount(name)
                        raise
                else:
                    await ctx.unmount(name)
                try:
                    os.replace(temporary, path)
                except OSError:
                    if enabled:
                        await ctx.unmount(name)
                    else:
                        original = load_plugin_registry(path)
                        await ctx.mount(next(p for p in original if p.name == name))
                    raise
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            return listing()

        ctx.provide('plugin.manager', {'list': listing, 'change': change})


Plugin = PluginManagerPlugin
