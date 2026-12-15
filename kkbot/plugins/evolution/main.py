"""Server-owned queue and version review for KKBot self-improvement."""
import asyncio
import itertools
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path

from ..observability.logging import get_logger
from ..base import BuiltinPlugin
from ..messaging.message_processor import TERMINAL_EVENTS
from .git import apply_version, candidate_diff, checkout, git, git_target, snapshot
from .planning import plan, validate_design
from .preview import PREVIEW_ROOT, Previews
from .store import ACTIVE, EvolutionStore

EVOLUTION = 'task.evolution'
SESSION_PREFIX = 'evolution-'
SOURCE = Path(__file__).resolve().parents[3]
log = get_logger(__name__)


def now():
    return datetime.now(timezone.utc).isoformat()


def field(payload, name, limit, *, required=False):
    value = payload.get(name, '')
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f'字段 {name} 无效')
    return value.strip()


async def atomic_io(function, *args, **kwargs):
    """Let Git finish its transaction before the owning task is cancelled."""
    job = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        await asyncio.gather(job, return_exceptions=True)
        raise


class Evolution:
    def __init__(self, workspace, sessions, execute, load_model, resolve_workspace, processor, approval, questions,
                 foreground):
        self.workspace = Path(workspace).resolve()
        self.directory = self.workspace / 'evolution'
        self.store = EvolutionStore(self.directory)
        self.sessions, self.execute, self.load_model = sessions, execute, load_model
        self.resolve_workspace, self.processor = resolve_workspace, processor
        self.approval, self.questions, self.foreground = approval, questions, foreground
        self.previews = Previews(self.directory / 'previews', SOURCE)
        self.preview_instance = bool(os.environ.get(PREVIEW_ROOT))
        self.worker = None
        self.wakeup = asyncio.Event()
        self.lease = asyncio.Lock()
        self.git_lock = asyncio.Lock()
        self.running = {}
        self.by_run = {}
        self.pending = {}
        self.manual = None
        self.closing = False
        self.target = None
        self.target_expires = 0

    @property
    def db(self):
        return self.store.db

    def preferences(self):
        row = self.db.execute('SELECT enabled,paused FROM preferences').fetchone()
        return {'enabled': bool(row[0]), 'paused': bool(row[1])}

    def set_preferences(self, payload):
        if self.preview_instance:
            raise ValueError('试用实例中的后台执行已关闭')
        prefs = self.preferences()
        if not payload or payload.keys() - prefs.keys() or any(type(value) is not bool for value in payload.values()):
            raise ValueError('自动执行设置无效')
        prefs.update(payload)
        with self.db:
            self.db.execute('UPDATE preferences SET enabled=?,paused=?', (prefs['enabled'], prefs['paused']))
        self.wakeup.set()
        return prefs

    def indicator(self):
        rows = self.db.execute("""SELECT id, status_revision FROM tasks
            WHERE status IN ('waiting','review','suggested','failed','interrupted','selecting')""")
        updates = [f'{task_id}:{revision}' for task_id, revision in rows]
        return {'attention': len(updates), 'updates': updates, 'preview': self.preview_instance}

    async def overview(self):
        if time.monotonic() >= self.target_expires:
            self.target_expires = time.monotonic() + 15
            self.target = None
            if (SOURCE / '.git').exists() and not self.preview_instance:
                try:
                    repo, branch, _ = await asyncio.to_thread(git_target, SOURCE)
                    self.target = {'directory': str(repo), 'branch': branch}
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
        return {**self.indicator(), 'goal_selection': True, 'preferences': self.preferences(), 'tasks': self.store.list(compact=True),
                'target': self.target, 'projects': self.sessions.projects()}

    async def create(self, payload, *, source='user', parent=None):
        if not isinstance(payload, dict):
            raise ValueError('任务格式无效')
        title = field(payload, 'title', 180, required=True)
        prompt = field(payload, 'prompt', 16000, required=True)
        criteria = field(payload, 'criteria', 8000, required=payload.get('kind') != 'code' and not parent)
        kind = payload.get('kind', 'general')
        if kind not in ('general', 'code'):
            raise ValueError('任务类型无效')
        mode = payload.get('execution_mode', 'safe')
        selection = field(payload, 'directory', 4096)
        base = branch = None
        if parent:
            # Follow-ups inherit the workspace, branch and execution profile of the approved task.
            kind, mode, selection = parent['kind'], parent['execution_mode'], parent['directory']
        if kind == 'code':
            if mode not in ('safe', 'auto'):
                raise ValueError('代码任务使用自动模式')
            mode = 'auto'
            directory = SOURCE if not selection or Path(selection) == SOURCE else self.resolve_workspace(selection)
            if parent:
                directory = Path(selection)
            directory, branch, base = await asyncio.to_thread(
                git_target, directory, parent['branch'] if parent else field(payload, 'branch', 240))
        else:
            if mode not in ('safe', 'ask'):
                raise ValueError('常规任务仅支持安全模式或工具执行前询问')
            directory = self.resolve_workspace(selection)
        status = 'suggested' if source == 'suggestion' else 'queued'
        task_id = uuid.uuid4().hex
        parent_id = parent['id'] if parent else None
        with self.db:
            duplicates = self.db.execute("""SELECT id FROM tasks WHERE title=? AND prompt=? AND directory=?
                AND parent_task IS ? AND status IN ('queued','running','waiting','suggested','review','selecting')""",
                                         (title, prompt, str(directory), parent_id)).fetchone()
            if duplicates:
                return self.store.task(duplicates[0])
            self.db.execute("""INSERT INTO tasks
                (id,title,prompt,criteria,kind,source,status,position,directory,branch,base,parent_task,created_at,execution_mode)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (task_id,title,prompt,criteria,kind,source,status,self.store.next_position(),
                             str(directory),branch,base,parent_id,now(),mode))
        self.wakeup.set()
        return self.store.task(task_id)

    async def from_agent(self, run_id, action, payload):
        parent_id = self.by_run.get(run_id)
        parent = self.store.task(parent_id) if parent_id else None
        if action == 'follow_up':
            if not parent or parent['parent_task']:
                raise ValueError('只有用户交付的队列任务可直接安排后续事项，请将新方向作为建议')
            return await self.create(payload, source='agent', parent=parent)
        if action == 'enqueue' and not parent:
            return await self.create(payload)
        return await self.create(payload, source='suggestion', parent=parent)

    def select_goals(self, task, ids):
        if task['status'] != 'selecting' or not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ValueError('请选择待优化目标')
        with self.db:
            goals = [g for g in self.store.rows('SELECT * FROM goals WHERE direction=? ORDER BY rowid', (task['id'],))
                     if g['id'] in ids]
            if len(goals) != len(ids) or any(g['batch'] for g in goals):
                raise ValueError('目标已入队或不属于此方向，请刷新')
            batch = uuid.uuid4().hex
            title = goals[0]['title'] + (f" 等 {len(goals)} 项" if len(goals) > 1 else '')
            scope = '\n\n'.join(g['title'] + '\n' + g['description'] for g in goals)
            criteria = '\n'.join(g['title'] + '：' + g['criteria'] for g in goals)
            self.db.execute("""INSERT INTO tasks
                (id,title,prompt,criteria,kind,source,status,position,directory,branch,base,created_at,execution_mode,direction)
                VALUES (?,?,?,?,'code','user','queued',?,?,?,?,?,'auto',?)""",
                (batch,title,scope,criteria,self.store.next_position(),task['directory'],task['branch'],task['base'],now(),task['id']))
            self.db.executemany('UPDATE goals SET batch=? WHERE id=?', [(batch,g['id']) for g in goals])
            if not self.db.execute('SELECT 1 FROM goals WHERE direction=? AND batch IS NULL', (task['id'],)).fetchone():
                self.db.execute("UPDATE tasks SET status='planned',message='目标已全部加入执行队列' WHERE id=?", (task['id'],))

    async def analyze(self, model, task):
        result = await plan(model, task, task['base'], '拆解方向')
        goals = result.get('goals')
        if not isinstance(goals, list) or not 1 <= len(goals) <= 10:
            raise ValueError('模型需要返回 1 至 10 个具体目标')
        with self.db:
            for goal in goals:
                if not isinstance(goal, dict):
                    raise ValueError('目标格式无效')
                self.db.execute('INSERT INTO goals VALUES (?,?,?,?,?,NULL)', (uuid.uuid4().hex,task['id'],
                    field(goal,'title',180,required=True),field(goal,'description',4000,required=True),
                    field(goal,'criteria',2000,required=True)))
            self.db.execute("UPDATE tasks SET status='selecting',message='请选择要实施的目标' WHERE id=?", (task['id'],))

    def can_validate(self, run_id):
        return run_id in self.by_run and self.store.task(self.by_run[run_id])['kind'] == 'code'

    async def validate(self, run_id, steps):
        if not self.can_validate(run_id):
            raise ValueError('仅代码队列任务可验证自己的候选版本')
        task = self.store.task(self.by_run[run_id])
        repository = Path(task['directory'])
        worktree = self.directory / 'checkouts' / run_id
        parent = await asyncio.to_thread(git, worktree, 'rev-parse', 'HEAD')
        reference = f'refs/kkbot/evolution/checks/{run_id}'
        try:
            commit = await atomic_io(snapshot, worktree, parent, parent, reference, task['title'], 'KKBot 验证快照')
            evidence = self.directory / 'evidence' / run_id / (uuid.uuid4().hex + '.png') if steps else None
            if evidence:
                evidence.parent.mkdir(parents=True, exist_ok=True)
            result = await self.previews.validate({**task, 'id': 'check-' + run_id},
                                                  {'number': 0, 'commit': commit or parent}, steps, evidence)
            if evidence and evidence.is_file():
                result['screenshot'] = f"/api/evolution/{task['id']}/attempts/{run_id}/evidence/{evidence.name}"
            return result
        finally:
            await atomic_io(git, repository, 'update-ref', '-d', reference)

    def evidence(self, task_id, attempt, filename):
        if not self.db.execute('SELECT 1 FROM attempts WHERE task_id=? AND id=?', (task_id, attempt)).fetchone():
            raise KeyError('任务执行记录不存在')
        path = self.directory / 'evidence' / attempt / filename
        if not path.is_file() or path.is_symlink():
            raise KeyError('验证截图不存在')
        return path

    def reorder(self, ids):
        ready = [row['id'] for row in self.store.list() if row['status'] == 'queued']
        if (not isinstance(ids, list) or not all(isinstance(item, str) for item in ids)
                or len(ids) != len(ready) or set(ready) != set(ids)):
            raise ValueError('队列已变化，请刷新后排序')
        positions = self.db.execute("SELECT position FROM tasks WHERE status='queued' ORDER BY position").fetchall()
        with self.db:
            self.db.executemany('UPDATE tasks SET position=? WHERE id=?', [(row[0], item) for row, item in zip(positions, ids)])
        self.wakeup.set()

    def detail(self, task_id):
        task = self.store.task(task_id)
        attempts = self.store.rows('SELECT * FROM attempts WHERE task_id=? ORDER BY rowid DESC', (task_id,))
        versions = self.store.rows('SELECT * FROM versions WHERE task_id=? ORDER BY number DESC', (task_id,))
        for version in versions:
            version['preview'] = self.previews.running(task_id, version['number'])
        goals = self.store.rows('SELECT * FROM goals WHERE direction=? OR batch=? ORDER BY rowid', (task_id,task_id))
        stages = self.store.rows('''SELECT s.* FROM stages s JOIN attempts a ON a.id=s.attempt
                                   WHERE a.task_id=? ORDER BY a.rowid DESC,s.rowid''', (task_id,))
        return {'task': task, 'goals': goals, 'stages': stages, 'versions': versions, 'attempts': attempts, 'pending': self.pending.get(task_id)}

    def events(self, task_id, attempt, after):
        row = self.db.execute('SELECT 1 FROM attempts WHERE task_id=? AND id=?', (task_id, attempt)).fetchone()
        if row is None:
            raise KeyError('任务执行记录不存在')
        return list(itertools.islice(self.sessions.events_after(attempt, after), 150))

    async def start(self):
        if not self.preview_instance:
            self.worker = asyncio.create_task(self._worker(), name='kkbot-evolution')

    async def close(self):
        self.closing = True
        tasks = ([self.worker] if self.worker else []) + list(self.running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await self.previews.close()
        finally:
            self.store.close()

    def foreground_busy(self):
        return bool(self.processor.inbox.ids or self.foreground())

    async def checkpoint(self):
        waiting = self.foreground_busy()
        while self.foreground_busy():
            await asyncio.sleep(.15)
        return waiting

    def _ready(self, row):
        if not row['parent_task']:
            return True
        parent = self.store.task(row['parent_task'])
        if parent['status'] in ('selecting', 'planned'):
            # Older queues can depend on a task that is now split into approved batches.
            batches = self.db.execute('SELECT status FROM tasks WHERE direction=?', (parent['id'],)).fetchall()
            return bool(batches) and all(batch[0] == 'done' for batch in batches)
        return parent['status'] == 'done'

    async def _worker(self):
        while True:
            self.wakeup.clear()
            prefs = self.preferences()
            if not self.foreground_busy() and not self.lease.locked():
                jobs = [row for row in self.store.list() if row['status'] == 'queued' and self._ready(row)]
                candidate = next((job for job in jobs if job['id'] == self.manual), None)
                if candidate is None and prefs['enabled'] and not prefs['paused']:
                    last = self.db.execute("""SELECT t.direction FROM attempts a JOIN tasks t ON a.task_id=t.id
                                              WHERE t.direction IS NOT NULL ORDER BY a.rowid DESC LIMIT 1""").fetchone()
                    candidate = next((job for job in jobs if last and job['direction'] == last[0]),
                                     next(iter(jobs), None))
                if candidate:
                    await self.lease.acquire()
                    task_id = candidate['id']
                    if task_id == self.manual:
                        self.manual = None
                    self.store.update(task_id, status='running', message='正在准备任务')
                    self.running[task_id] = asyncio.create_task(self._run(candidate))
            try:
                await asyncio.wait_for(self.wakeup.wait(), .5)
            except asyncio.TimeoutError:
                pass

    async def _run(self, task):
        task_id = task['id']
        run_id, session_id = uuid.uuid4().hex, SESSION_PREFIX + task_id
        workdir = Path(task['directory'])
        terminal = None
        holding = True
        started = False
        interactions = asyncio.Lock()

        stage_name = None

        def stage(name, status, content='', screenshot=None):
            nonlocal stage_name
            stage_name = name if status == 'running' else None
            with self.db:
                self.db.execute("""INSERT INTO stages VALUES (?,?,?,?,?) ON CONFLICT(attempt,name)
                                DO UPDATE SET status=excluded.status,content=excluded.content,screenshot=excluded.screenshot""",
                                (run_id,name,status,content,screenshot))
            if status == 'running':
                self.store.update(task_id, message=name)

        def emit(event):
            nonlocal terminal
            self.sessions.append_event(run_id, event)
            if event.get('type') in TERMINAL_EVENTS:
                terminal = event
            elif event.get('type') == 'tool_start':
                self.store.update(task_id, message='正在执行 ' + event['tool'])
            elif event.get('node') == 'llm' and event.get('status') == 'running':
                self.store.update(task_id, message='正在请求模型')

        async def checkpoint():
            if self.foreground_busy():
                self.store.update(task_id, message='等待前台任务让出资源')
                await self.checkpoint()

        async def wait_for_user(call):
            nonlocal holding
            requests = ('approval_request', 'user_question')

            def observe(event):
                if event['type'] in requests:
                    self.pending[task_id] = event
                    self.store.update(task_id, status='waiting', message='等待你处理')
                emit(event)

            async with interactions:
                holding = False
                self.lease.release()
                self.wakeup.set()
                try:
                    answer = await call(observe)
                finally:
                    self.pending.pop(task_id, None)
                await self.lease.acquire()
                holding = True
                self.store.update(task_id, status='running', message='正在继续')
                await checkpoint()
                return answer

        try:
            model, model_id, _ = self.load_model(None, None)
            task_mode = 'code' if task['kind'] == 'code' else 'general'
            # Code tasks queued before this change may still store 'safe'.
            execution_mode = 'auto' if task_mode == 'code' else task['execution_mode']
            parent = task['base']
            base = parent
            if task_mode == 'code' and not task['direction'] and not task['parent_version']:
                await checkpoint()
                self.store.update(task_id, message='正在只读分析优化方向')
                await self.analyze(model, task)
                return
            if task_mode == 'code':
                if task['parent_version']:
                    version = self.store.version(task_id, task['parent_version'])
                    parent, base = version['commit'], version['base']
                elif task['parent_task'] or task['direction']:
                    # The follow-up starts at the accepted branch tip, including its prerequisite.
                    _, _, base = await asyncio.to_thread(git_target, workdir, task['branch'])
                    parent = base
                workdir = self.directory / 'checkouts' / run_id
                await atomic_io(checkout, Path(task['directory']), workdir, parent)
            prompt = f"{task['title']}\n\n{task['prompt']}\n\n验收标准\n{task['criteria']}"
            if task['feedback']:
                prompt += '\n\n用户对所选版本的反馈\n' + task['feedback']
            if task_mode == 'code':
                guidance = await asyncio.to_thread(
                    files(__package__).joinpath('code_guidance.md').read_text, encoding='utf-8')
                prompt += '\n\n' + guidance.strip()
            with self.db:
                self.db.execute('INSERT INTO attempts VALUES (?,?,?,?,?)', (run_id, task_id, session_id, str(workdir), now()))
            if task_mode == 'code':
                await checkpoint()
                stage('设计方案', 'running')
                last_failure = self.db.execute("""SELECT s.name,s.content FROM stages s JOIN attempts a ON a.id=s.attempt
                                               WHERE a.task_id=? AND s.status='failed' ORDER BY a.rowid DESC LIMIT 1""",
                                               (task_id,)).fetchone()
                context = dict(task)
                if last_failure:
                    context['feedback'] = (context['feedback'] or '') + '\n上次失败的阶段与原因\n' + '\n'.join(last_failure)
                    prompt += '\n' + context['feedback']
                design, tests, steps = validate_design(await plan(model, context, parent, '设计方案'))
                with self.db:
                    self.db.execute('INSERT INTO verification_plans VALUES (?,?,?)',
                                    (run_id,json.dumps(tests),json.dumps(steps)))
                browser_plan = '\n'.join(f"{i}. {s['action']} {s['selector']} {s.get('value', '')}".rstrip()
                                         for i, s in enumerate(steps, 1))
                stage('设计方案', 'done', design + '\n\n代码测试\n' + '\n'.join(tests) +
                      '\n\n浏览器操作\n' + browser_plan)
                prompt += '\n\n本次实施方案\n' + design + '\n验收测试\n' + '\n'.join(tests) + '\n' + json.dumps(steps, ensure_ascii=False)
                stage('代码开发', 'running')
            self.sessions.start(session_id, run_id, prompt, model_id, str(workdir),
                                task_mode=task_mode)
            started = True
            self.by_run[run_id] = task_id
            emit({'type': 'started', 'task_mode': task_mode, 'execution_mode': execution_mode})
            await checkpoint()
            await self.execute(prompt, [], model, workdir, emit, run_id,
                               execution_mode=execution_mode,
                               approval=lambda cmd, cwd, reason: wait_for_user(
                                   lambda publish: self.approval.request(run_id, publish, cmd, cwd, reason, timeout=None)),
                               ask_user=lambda question: wait_for_user(
                                   lambda publish: self.questions.request(run_id, publish, question)),
                               task_mode=task_mode,
                               checkpoint=checkpoint)
            if not terminal or terminal['type'] != 'response' or terminal.get('stop_reason'):
                raise ValueError((terminal or {}).get('message', '任务未完成，请查看执行轨迹'))
            summary = terminal['content'][:12000]
            if task_mode == 'code':
                number = self.store.next_version(task_id)
                commit = await atomic_io(snapshot, workdir, base, parent, f'refs/kkbot/evolution/attempts/{run_id}', task['title'], summary)
                if not commit:
                    raise ValueError('本次开发未产生候选改动')
                stage('代码开发', 'done', summary + '\n\nGit ' + commit)
                await checkpoint()
                stage('代码测试', 'running')
                output = await self.previews.test_commit(task, commit, tests)
                stage('代码测试', 'done', output)
                await checkpoint()
                stage('浏览器实测', 'running')
                evidence = self.directory / 'evidence' / run_id / (uuid.uuid4().hex + '.png')
                evidence.parent.mkdir(parents=True, exist_ok=True)
                result = await self.previews.validate({**task, 'id': 'verify-' + run_id},
                                                      {'number': number, 'commit': commit}, steps, evidence)
                if not result['ok']:
                    raise ValueError(result.get('error') or '浏览器实测失败')
                if not evidence.is_file():
                    raise ValueError('浏览器实测未保存截图')
                screenshot = f"/api/evolution/{task_id}/attempts/{run_id}/evidence/{evidence.name}"
                stage('浏览器实测', 'done', json.dumps(result['checks'], ensure_ascii=False, indent=2), screenshot)
                await atomic_io(git, task['directory'], 'update-ref', self.ref(task_id, number), commit)
                status = 'review'
                with self.db:
                    self.db.execute('INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                                        (task_id,number,task['parent_version'],base,commit,summary,run_id,'review',None,None,now()))
            else:
                status = 'done'
            self.store.update(task_id, status=status, message=summary)
        except asyncio.CancelledError:
            if stage_name:
                stage(stage_name, 'interrupted', '执行中断')
            if started and not terminal:
                emit({'type': 'interrupted' if self.closing else 'cancelled'})
            self.store.update(task_id, status='interrupted' if self.closing else 'cancelled',
                              message='服务已停止，查看上次记录后可重新运行' if self.closing else '任务已停止')
            raise
        except Exception as exc:
            if stage_name:
                stage(stage_name, 'failed', str(exc)[-12000:])
            if started and not terminal:
                emit({'type': 'error', 'message': str(exc)[:4000]})
            self.store.update(task_id, status='failed', message=str(exc)[:4000])
            log.warning('Evolution task failed id={}: {}', task_id, exc)
        finally:
            self.by_run.pop(run_id, None)
            self.running.pop(task_id, None)
            self.pending.pop(task_id, None)
            if holding:
                self.lease.release()
            self.wakeup.set()

    def task_action(self, task_id, action, payload):
        task = self.store.task(task_id)
        status = task['status']
        if self.preview_instance:
            raise ValueError('试用实例中的后台执行已关闭')
        if action == 'select_goals':
            self.select_goals(task, payload.get('ids'))
        elif action == 'stop' and task_id in self.running:
            self.running[task_id].cancel()
        elif action == 'admit' and status == 'suggested':
            self.store.update(task_id, status='queued')
        elif action == 'remove' and status in ('queued', 'suggested'):
            if self.manual == task_id:
                self.manual = None
            self.store.update(task_id, status='cancelled', message='已移出队列')
        elif action == 'retry' and status in ('failed', 'cancelled', 'interrupted'):
            self.store.update(task_id, status='queued', message='', position=self.store.next_position())
        elif action == 'run' and status == 'queued' and self._ready(task):
            if self.manual and self.manual != task_id:
                raise ValueError('已有另一项任务等待手动运行')
            self.manual = task_id
        elif action in ('approve', 'answer') and status == 'waiting':
            current = next((run_id for run_id, owner in self.by_run.items() if owner == task_id), None)
            request_id = field(payload, 'request_id', 100, required=True)
            valid = (self.approval.decide(current, request_id, payload.get('approved')) if action == 'approve'
                     else self.questions.answer(current, request_id, payload.get('answer')))
            if not valid:
                raise ValueError('请求已失效或回答不符合要求')
            self.pending.pop(task_id, None)
        else:
            raise ValueError('当前任务状态不支持此操作')
        self.wakeup.set()

    @staticmethod
    def ref(task_id, number):
        return f'refs/kkbot/evolution/{task_id}/v{number}'

    async def version_action(self, task_id, number, action, payload):
        async with self.git_lock:
            task, version = self.store.task(task_id), self.store.version(task_id, number)
            if action == 'diff':
                return {'diff': await asyncio.to_thread(candidate_diff, Path(task['directory']), version)}
            if self.preview_instance:
                raise ValueError('请在主实例中管理候选版本')
            if action == 'preview':
                return await self.previews.open(task, version)
            if action == 'close_preview':
                await self.previews.stop(task_id, number)
                return {}
            if task['status'] in (*ACTIVE, 'queued'):
                raise ValueError('请先结束当前执行再验收版本')
            if action == 'rework' and task['status'] != 'done' and version['status'] == 'review':
                feedback = field(payload, 'feedback', 8000, required=True)
                self.store.update(task_id, status='queued', parent_version=number, feedback=feedback,
                                  message='已根据反馈重新排队', position=self.store.next_position())
                self.wakeup.set()
                return {}
            if action == 'reject' and version['status'] == 'review':
                await self.previews.stop(task_id, number)
                with self.db:
                    self.db.execute("UPDATE versions SET status='rejected' WHERE task_id=? AND number=?", (task_id,number))
                    if task['status'] == 'review' and not self.db.execute(
                            "SELECT 1 FROM versions WHERE task_id=? AND status='review'", (task_id,)).fetchone():
                        self.db.execute("UPDATE tasks SET status='cancelled',message='候选已撤销' WHERE id=?", (task_id,))
                return {}
            if action in ('accept', 'revert'):
                return await self._finalize(task, version, action)
            raise ValueError('当前版本状态不支持此操作')

    async def _finalize(self, task, version, action):
        task_id, number = task['id'], version['number']
        revert = action == 'revert'
        if version['reverted'] and revert:
            return {'commit': version['reverted']}
        if version['accepted'] and not revert:
            return {'commit': version['accepted']}
        if (revert and version['status'] != 'accepted') or (
                not revert and (task['status'] == 'done' or version['status'] != 'review')):
            raise ValueError('当前版本状态不支持此操作')
        operation = f'KKBot-Evolution-Operation: {task_id}/{number}/{action}'
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO operations VALUES (?,?,?,?,NULL,NULL)',
                            (task_id,number,action,operation))
        previous = self.db.execute(
            'SELECT integration_number FROM operations WHERE task_id=? AND version=? AND action=?',
            (task_id,number,action)).fetchone()[0]
        if previous and not revert:
            integrated = self.store.version(task_id, previous)
            _, _, head = await asyncio.to_thread(git_target, task['directory'], task['branch'])
            if head == integrated['base'] and integrated['status'] == 'review':
                return {'review': previous}
        number_new = self.store.next_version(task_id)
        state, commit, base = await atomic_io(
            apply_version, Path(task['directory']), task['branch'], self.directory / 'transactions' / uuid.uuid4().hex,
            version, task['title'], operation, self.ref(task_id,number_new), revert=revert)
        if state == 'review':
            summary = '目标分支已更新，请试用整合版本。'
            # An integration version may itself be integrated again. Reuse the reviewed test plan.
            origin = version
            while origin['attempt_id'] is None and origin['parent']:
                origin = self.store.version(task_id, origin['parent'])
            plan_row = self.db.execute('SELECT tests,steps FROM verification_plans WHERE attempt=?',
                                       (origin['attempt_id'],)).fetchone()
            steps = []
            if plan_row:
                output = await self.previews.test_commit(task, commit, json.loads(plan_row['tests']))
                summary += '\n代码测试\n' + output
                steps = json.loads(plan_row['steps'])
            result = await self.previews.validate({**task, 'id': 'integration-' + task_id},
                                                  {'number': number_new, 'commit': commit}, steps)
            if not result['ok']:
                raise ValueError(result.get('error') or '整合版本验证失败')
            summary += '\n整合版本已通过独立实例启动检查。\n' + json.dumps(result['checks'], ensure_ascii=False)
            with self.db:
                self.db.execute('INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                                (task_id,number_new,number,base,commit,summary + '\n\n原候选说明\n' +
                                 version['summary'],None,'review',None,None,now()))
                self.db.execute('UPDATE operations SET integration_number=? WHERE task_id=? AND version=? AND action=?',
                                (number_new,task_id,number,action))
                self.db.execute("UPDATE tasks SET status='review',message='目标分支已更新，请试用整合版本' WHERE id=?", (task_id,))
            return {'review': number_new}
        with self.db:
            if revert:
                self.db.execute("UPDATE versions SET status='reverted',reverted=? WHERE task_id=? AND number=?", (commit,task_id,number))
                self.db.execute("UPDATE tasks SET status='cancelled',message='正式提交已回退' WHERE id=?", (task_id,))
            else:
                self.db.execute("UPDATE versions SET status='accepted',accepted=? WHERE task_id=? AND number=?", (commit,task_id,number))
                self.db.execute("UPDATE tasks SET status='done',message='所选版本已提交' WHERE id=?", (task_id,))
            self.db.execute('UPDATE operations SET result=? WHERE task_id=? AND version=? AND action=?', (commit,task_id,number,action))
        if revert:
            await self.previews.stop(task_id, number)
        self.wakeup.set()
        return {'commit': commit}


class EvolutionPlugin(BuiltinPlugin):
    name = 'evolution'
    provides = (EVOLUTION,)
    requires = ('message.processor', 'approval.broker', 'question.broker')

    def __init__(self, config, *, workspace, sessions, execute, load_model, resolve_workspace, foreground):
        super().__init__(config)
        self.args = workspace, sessions, execute, load_model, resolve_workspace, foreground

    async def setup(self, ctx):
        workspace, sessions, execute, load_model, resolve_workspace, foreground = self.args
        queue = Evolution(workspace, sessions, execute, load_model, resolve_workspace, ctx.get('message.processor'),
                          ctx.get('approval.broker'), ctx.get('question.broker'), foreground)
        await queue.start()
        ctx.provide(EVOLUTION, queue)
        ctx.effect(queue.close)


Plugin = EvolutionPlugin
