"""Build a static catalog of declared plugins without starting them."""
from importlib.resources import files

from ....config_io import read_mapping
from ....cordis import PluginError
from ..._legacy_imports import canonical_entry
from ...agent.composition import task_plugin_classes
from ...loader import RETIRED_PLUGIN_ENTRIES, resolve_plugin
from ...server.composition import SERVER_PLUGINS
from ...settings.paths import AppPaths

# These legacy entries were placeholders and never provided running services.
_RETIRED_ENTRIES = {canonical_entry(entry) for entry in RETIRED_PLUGIN_ENTRIES} | {
    'kkbot.plugins.agent.context.skills.main:SkillsServicePlugin',
    'kkbot.plugins.agent.context.skills:SkillsServicePlugin',
}


def catalog(application):
    records = {}

    def add(entry, name, inject, provides, scope, status):
        item = records.setdefault(entry, {'id': entry, 'name': name, 'inject': list(inject),
                                          'provides': list(provides), 'scopes': [], 'status': status})
        if scope not in item['scopes']:
            item['scopes'].append(scope)
        if status == '已启用':
            item['status'] = status

    def add_class(cls, scope, status):
        add(f'{cls.__module__}:{cls.__qualname__}', cls.name, cls.inject, cls.provides, scope, status)

    for cls in task_plugin_classes():
        add_class(cls, 'task', '任务时加载')
    for cls in SERVER_PLUGINS:
        add_class(cls, 'server', '服务启动时加载')

    for plugin in application['plugins']:
        add(plugin['entry'], plugin['name'], plugin['inject'], plugin['provides'], 'application', '已启用')

    defaults = read_mapping(files('kkbot').joinpath('plugins.yaml')).get('plugins', {})
    path = AppPaths.default().plugins
    configured = read_mapping(path).get('plugins', {}) if path.exists() else {}
    entries = {**defaults, **configured}
    builtin_references = {item['entry'] for item in defaults.values()} | records.keys()
    builtin_references |= {entry.replace('.main:', ':') for entry in builtin_references}
    for name, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        reference = entry.get('entry', '')
        if not isinstance(reference, str) or ':' not in reference:
            continue
        canonical = canonical_entry(reference)
        if canonical in records or canonical in _RETIRED_ENTRIES:
            continue
        # Disabled third-party plugins must never be imported just for display.
        if canonical not in builtin_references:
            records.setdefault(reference, {'id': reference, 'name': name, 'inject': [], 'provides': [],
                                           'scopes': ['application'], 'status': '未启用', 'unavailable': True})
            continue
        try:
            cls = resolve_plugin(canonical)
        except PluginError:
            # Ignore entries left behind by removed built-in plugins.
            continue
        if f'{cls.__module__}:{cls.__qualname__}' not in records:
            add_class(cls, 'application', '未启用')

    edges = []
    for consumer in records.values():
        for service in consumer['inject']:
            for provider in records.values():
                if provider is not consumer and service in provider['provides'] and set(provider['scopes']) & set(consumer['scopes']):
                    edges.append({'from': provider['id'], 'to': consumer['id'], 'service': service})
    return {'plugins': list(records.values()), 'edges': edges}
