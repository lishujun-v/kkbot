"""Validate a plugin set before allowing it to acquire resources."""
import re
from copy import deepcopy
from importlib import import_module
from importlib.resources import files
from inspect import isclass
from pathlib import Path
from ..config_io import read_mapping
from packaging.version import InvalidVersion, Version
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from ..cordis import PluginError
from ._legacy_imports import canonical_entry, canonical_module
from .base import Plugin


# Ignore the removed task plugin in copies of the old default registry.
RETIRED_PLUGIN_ENTRIES = {canonical_entry(entry) for entry in (
    'kkbot.plugins.tools.baidu_search.main:BaiduSearchPlugin',
    'kkbot.plugins.tools.baidu_search:BaiduSearchPlugin',
)}


def _merge_config(defaults, overrides):
    result = deepcopy(defaults)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge_config(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def load_plugin_registry(path):
    """Create enabled plugins from a YAML or legacy TOML registry, without mounting them.

    Entries may point to a plugin package or its main module; config.yaml is
    read from the plugin package. Importing never activates the plugin.
    """
    try:
        document = read_mapping(Path(path))
    except (OSError, ValueError) as exc:
        raise PluginError(f'Cannot read plugin registry {path}: {exc}') from exc
    entries = document.get('plugins', {})
    if not isinstance(entries, dict):
        raise PluginError('Plugin registry: plugins must be a table')
    instances = []
    for name, entry in entries.items():
        if not isinstance(entry, dict) or not isinstance(entry.get('enabled'), bool):
            raise PluginError(f'{name}: enabled must be a boolean')
        if not entry['enabled']:
            continue
        reference = entry.get('entry')
        if not isinstance(reference, str) or reference.count(':') != 1:
            raise PluginError(f'{name}: entry must be a module:class reference')
        if canonical_entry(reference) in RETIRED_PLUGIN_ENTRIES:
            continue
        cls = resolve_plugin(reference)
        if not issubclass(cls, Plugin):
            raise PluginError(f'{name}: plugin must inherit Plugin')
        if getattr(cls, 'name', None) != name:
            raise PluginError(f'{name}: entry name does not match registry ID')
        overrides = entry.get('config', {})
        if not isinstance(overrides, dict):
            raise PluginError(f'{name}: config must be a table')
        try:
            module = import_module(canonical_module(reference.split(':', 1)[0]))
            package = module.__name__ if hasattr(module, '__path__') else module.__package__
            config_path = files(package).joinpath('config.yaml')
            if not config_path.is_file():  # External plugins from before the YAML migration.
                config_path = files(package).joinpath('config.toml')
            defaults = read_mapping(config_path)
        except (OSError, TypeError, ModuleNotFoundError, ValueError) as exc:
            raise PluginError(f'{name}: cannot read default configuration: {exc}') from exc
        instances.extend(create_plugins([cls], {name: _merge_config(defaults, overrides)}))
    # Registries created before logging existed keep getting the coloured sinks.
    if 'logging' not in entries and any(p.name == 'server' for p in instances):
        from .observability.logging import LoggingPlugin
        instances.insert(0, LoggingPlugin({}))
    # Registries created before inspection existed remain usable without rewriting them.
    if 'inspection' not in entries and any(p.name == 'server' for p in instances):
        from .observability.inspection import InspectionPlugin
        instances.append(InspectionPlugin({}))
    if 'session' not in entries and any(p.name == 'server' for p in instances):
        from .sessions.session import SessionPlugin
        instances.append(SessionPlugin({}))
    if 'plugin-manager' not in entries and any(p.name == 'server' for p in instances):
        from .plugin_manager import PluginManagerPlugin
        instances.append(PluginManagerPlugin({}))
    if 'discussion' not in entries and any(p.name == 'server' for p in instances):
        from .discussion import DiscussionPlugin
        instances.append(DiscussionPlugin({}))
    if 'desktop' not in entries and any(p.name == 'server' for p in instances):
        from .desktop import DesktopPlugin
        instances.append(DesktopPlugin({}))
    validate_plugins(instances)
    return instances


def validate_plugins(plugins):
    names = set()
    providers = {}
    for plugin in plugins:
        name = getattr(plugin, 'name', None)
        if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name):
            raise PluginError(f'Invalid plugin name: {name!r}')
        if name in names:
            raise PluginError(f'Duplicate plugin: {name}')
        names.add(name)
        try:
            version = plugin.version
            if not isinstance(version, str):
                raise InvalidVersion(str(version))
            Version(version)
        except (AttributeError, InvalidVersion) as exc:
            raise PluginError(f'{name}: invalid version') from exc
        if getattr(plugin, 'api_version', None) != '1':
            raise PluginError(f'{name}: incompatible api_version')
        inject = getattr(plugin, 'inject', getattr(plugin, 'requires', None))
        for field, value in (('inject', inject), ('provides', getattr(plugin, 'provides', None))):
            if (not isinstance(value, tuple) or any(not isinstance(x, str) or not x for x in value)
                    or len(value) != len(set(value))):
                raise PluginError(f'{name}: invalid {field}')
        if set(inject) & set(plugin.provides):
            raise PluginError(f'{name}: required and provided services overlap')
        if not callable(getattr(plugin, 'setup', None)):
            raise PluginError(f'{name}: missing setup')
        try:
            schema = plugin.config_schema
            if not isinstance(schema, dict):
                raise SchemaError('schema must be an object')
            Draft202012Validator.check_schema(schema)
        except (AttributeError, SchemaError, ValidationError) as exc:
            raise PluginError(f'{name}: invalid schema or default configuration: {exc}') from exc
        for service in plugin.provides:
            if service in providers:
                raise PluginError(f'{name}: duplicate provider for {service}: {providers[service].name}')
            providers[service] = plugin
    for plugin in plugins:
        missing = set(getattr(plugin, 'inject', getattr(plugin, 'requires', ()))) - providers.keys()
        if missing:
            raise PluginError(f'{plugin.name}: missing services: {sorted(missing)}')
    resolved = set()
    remaining = list(plugins)
    while remaining:
        ready = [p for p in remaining if set(getattr(p, 'inject', getattr(p, 'requires', ()))) <= resolved]
        if not ready:
            raise PluginError(f'Circular plugin dependencies: {[p.name for p in remaining]}')
        for plugin in ready:
            resolved.update(plugin.provides)
            remaining.remove(plugin)


async def mount_plugins(runtime, plugins):
    validate_plugins(plugins)
    for plugin in plugins:
        await runtime.mount(plugin)
    runtime.ensure_ready()


def resolve_plugin(reference):
    """Resolve a plugin class or ``package.module[:ClassName]`` reference.

    A module reference without a class suffix must export ``Plugin``. Importing
    only resolves Python code; it never mounts the plugin or its dependencies.
    """
    if isclass(reference):
        return reference
    if not isinstance(reference, str) or not reference:
        raise PluginError(f'Invalid plugin reference: {reference!r}')
    module_name, separator, attribute = reference.partition(':')
    if not module_name or (separator and (not attribute or ':' in attribute)):
        raise PluginError(f'Invalid plugin reference: {reference!r}')
    try:
        module = import_module(canonical_module(module_name))
        cls = getattr(module, attribute if separator else 'Plugin')
    except (ImportError, AttributeError) as exc:
        raise PluginError(f'Cannot import plugin {reference!r}: {exc}') from exc
    if not isclass(cls):
        raise PluginError(f'{reference!r}: plugin entry must be a class')
    return cls


def create_plugins(classes, configs=None):
    """Import plugin classes and validate each configuration before construction."""
    classes = [resolve_plugin(reference) for reference in classes]
    configs = configs or {}
    if not isinstance(configs, dict):
        raise PluginError('Plugin configurations must be a mapping')
    names = {getattr(cls, 'name', None) for cls in classes}
    unknown = configs.keys() - names
    if unknown:
        raise PluginError(f'Configuration for unknown plugins: {sorted(unknown)}')
    instances = []
    for cls in classes:
        name = getattr(cls, 'name', '<unknown>')
        config = configs.get(name, {})
        try:
            schema = cls.config_schema
            if not isinstance(schema, dict):
                raise SchemaError('schema must be an object')
            Draft202012Validator.check_schema(schema)
            Draft202012Validator(schema).validate(config)
        except (AttributeError, SchemaError, ValidationError) as exc:
            raise PluginError(f'{name}: invalid configuration or schema: {exc}') from exc
        instances.append(cls(config))
    return instances
