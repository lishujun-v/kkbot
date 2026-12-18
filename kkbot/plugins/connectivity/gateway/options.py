"""Translate phone choices into validated inputs for the shared run service."""
import os

from ...agent.task_modes import DEFAULT_TASK_MODE, TASK_MODES, validate_task_mode
from ..catalog.main import DIRECTORIES, directory, visible

FIELDS = ('model_id', 'task_mode', 'workspace')


class RunOptions:
    def __init__(self, access):
        self.access = access

    def catalog(self, op, msg, grant):
        common = {'type', 'id', 'op'}
        if op == 'run_options' and grant['run_options'] and set(msg) == common:
            return dict(models=self.access.model_choices(), modes=TASK_MODES)
        if op == 'workspaces' and DIRECTORIES and grant['workspaces'] and set(msg) <= common | {'parts', 'after'}:
            parts = msg.get('parts', [])
            if not isinstance(parts, list) or len(parts) > 16:
                raise ValueError
            return directory(self.access.resolve_workspace(None), parts,
                             msg.get('after', ''), folders_only=True)
        raise ValueError

    def prepare(self, msg, grant):
        options = {}
        if 'model_id' in msg or 'task_mode' in msg:
            if not grant['run_options']:
                raise ValueError
            mode = validate_task_mode(msg.get('task_mode', DEFAULT_TASK_MODE))
            if mode != DEFAULT_TASK_MODE:
                options['task_mode'] = mode
            if 'model_id' in msg:
                model = msg['model_id']
                if not isinstance(model, str) or not any(p['id'] == model for p in self.access.model_choices()):
                    raise ValueError
                options['model_id'] = model
        if 'workspace' in msg:
            parts = msg['workspace']
            if (not grant['workspaces'] or not DIRECTORIES or not isinstance(parts, list)
                    or not 1 <= len(parts) <= 16 or not all(map(visible, parts))):
                raise ValueError
            root = self.access.resolve_workspace(None)
            selected = root.joinpath(*parts)
            flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
            fd = os.open(root, flags)
            try:
                for part in parts:
                    child = os.open(part, flags, dir_fd=fd)
                    os.close(fd)
                    fd = child
                if self.access.resolve_workspace(str(selected)) != selected:
                    raise ValueError
            finally:
                os.close(fd)
            options['workdir'] = str(selected)
        return options
