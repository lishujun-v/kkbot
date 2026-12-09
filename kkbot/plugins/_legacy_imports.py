"""Keep published plugin imports usable after reorganizing the packages."""
import sys
from importlib import import_module
from importlib.abc import Loader, MetaPathFinder
from importlib.util import spec_from_loader


_PREFIX = 'kkbot.plugins.'
_MOVED = {
    'tools': 'agent.tools',
    'context': 'agent.context',
    'prompt': 'agent.context.prompt',
    'memory': 'agent.context.memory',
    'skills': 'agent.context.skills',
    'environment': 'agent.environment',
    'flow': 'agent.flow',
    'inbox': 'messaging.inbox',
    'outbox': 'messaging.outbox',
    'message_processor': 'messaging.message_processor',
    'session': 'sessions.session',
    'session_commands': 'sessions.commands',
    'trace': 'observability.trace',
    'inspection': 'observability.inspection',
}


def canonical_module(name):
    if name.startswith('kikibot.plugins.'):
        name = _PREFIX + name.removeprefix('kikibot.plugins.')
    if not name.startswith(_PREFIX):
        return name
    package, dot, child = name[len(_PREFIX):].partition('.')
    return _PREFIX + _MOVED.get(package, package) + dot + child


def canonical_entry(reference):
    module, separator, attribute = reference.partition(':')
    return canonical_module(module) + separator + attribute


class PluginImportAlias(MetaPathFinder, Loader):
    def find_spec(self, fullname, path=None, target=None):
        if canonical_module(fullname) != fullname:
            return spec_from_loader(fullname, self)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        # Both import paths must return the same module and plugin classes.
        sys.modules[module.__name__] = import_module(canonical_module(module.__name__))


def install_aliases():
    if not any(isinstance(finder, PluginImportAlias) for finder in sys.meta_path):
        sys.meta_path.insert(0, PluginImportAlias())
