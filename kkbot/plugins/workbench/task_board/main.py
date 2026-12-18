"""Persistent daily task board, mounted as a Workbench service."""
import asyncio
import copy
import datetime as dt
import hashlib
import json
import os
import threading
import uuid
from pathlib import Path

from aiohttp import web

from ...base import BuiltinPlugin


def empty_day():
    return {'tasks': [], 'summary': {'progress': '', 'risk': '', 'plan': ''}}


class TaskBoard:
    def __init__(self, workspace):
        self.path = Path(workspace) / 'workbench' / 'task-board.json'
        self.lock = threading.RLock()

    def _read(self):
        if not self.path.exists():
            return {'version': 1, 'days': {}}
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('days'), dict):
            raise ValueError('任务看板数据格式无效')
        return data

    @staticmethod
    def _revision(data):
        return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name('.' + self.path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with temp.open('w', encoding='utf-8') as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    def read(self, today=None):
        with self.lock:
            data = self._read()
            key = (today or dt.date.today()).isoformat()
            if key not in data['days']:
                earlier = sorted(day for day in data['days'] if day < key)
                day = empty_day()
                if earlier:
                    day['copiedFrom'] = earlier[-1]
                    for task in data['days'][earlier[-1]]['tasks']:
                        if task.get('status') != 'done':
                            item = copy.deepcopy(task)
                            item.update(id=uuid.uuid4().hex, progress='')
                            day['tasks'].append(item)
                data['days'][key] = day
                self._write(data)
            return {'state': data, 'revision': self._revision(data)}

    def save(self, data, revision):
        with self.lock:
            current = self._read()
            if revision != self._revision(current):
                raise RuntimeError('看板已在其他页面更新，请重新加载后再编辑。')
            if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('days'), dict):
                raise ValueError('任务看板数据格式无效')
            for key, day in data['days'].items():
                if not isinstance(key, str) or dt.date.fromisoformat(key).isoformat() != key or not isinstance(day, dict):
                    raise ValueError('日期格式无效')
                if not isinstance(day.get('tasks'), list) or not isinstance(day.get('summary'), dict):
                    raise ValueError('任务数据格式无效')
                for task in day['tasks']:
                    if not isinstance(task, dict) or task.get('status') not in ('todo', 'doing', 'done'):
                        raise ValueError('任务状态无效')
            self._write(data)
            return self._revision(data)

    async def handle(self, request):
        if request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            raise web.HTTPForbidden()
        try:
            if request.method == 'GET':
                return web.json_response(await asyncio.to_thread(self.read), headers={'Cache-Control': 'no-store'})
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError('请求格式无效')
            revision = await asyncio.to_thread(self.save, payload.get('state'), payload.get('revision'))
            return web.json_response({'revision': revision})
        except RuntimeError as error:
            return web.json_response({'error': str(error)}, status=409)
        except (ValueError, TypeError, KeyError) as error:
            return web.json_response({'error': str(error) or '请求格式无效'}, status=400)


class TaskBoardPlugin(BuiltinPlugin):
    name = 'task-board'
    provides = ('web.task-board',)
    web_routes = (
        ('GET', '/api/workbench/task-board', 'web.task-board', 'handle'),
        ('PUT', '/api/workbench/task-board', 'web.task-board', 'handle'),
    )

    def __init__(self, config, *, workspace):
        super().__init__(config)
        self.service = TaskBoard(workspace)

    def setup(self, ctx):
        ctx.provide('web.task-board', self.service)
