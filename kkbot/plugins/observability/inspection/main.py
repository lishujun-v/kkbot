"""Observe application and task plugin runtimes without exposing service values."""
from ...base import BuiltinPlugin
from uuid import uuid4
from .catalog import catalog


class InspectionPlugin(BuiltinPlugin):
    name = 'inspection'
    provides = ('plugin.inspection',)

    def setup(self, ctx):
        tasks = {}

        def attach(run_id, runtime, kind='task'):
            scope_id = uuid4().hex
            tasks[scope_id] = (run_id, kind, runtime)
            return lambda: tasks.pop(scope_id, None)

        def snapshot():
            application = ctx.snapshot()
            return {'graph': catalog(application), 'application': application,
                    'tasks': [{'scope_id': key, 'run_id': run_id, 'kind': kind, **runtime.snapshot()}
                              for key, (run_id, kind, runtime) in tasks.items()]}

        ctx.provide('plugin.inspection', {'snapshot': snapshot, 'attach': attach})
        ctx.effect(tasks.clear)


Plugin = InspectionPlugin
