"""Persistent conversation and per-run event storage."""
import asyncio
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ...agent.context import estimate_tokens
from ...base import Plugin
from .display import load_display, load_summaries
from .blocks import archive_batch, install, read_events
from .file_references import with_file_references
from .plan_progress import is_plan_continuation, restore_plan


def now():
    return datetime.now(timezone.utc).isoformat()


class SessionStore:
    def __init__(self, workspace):
        path = Path(workspace) / 'sessions' / 'conversations.sqlite3'
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = path.resolve()
        self.db = sqlite3.connect(path)
        path.chmod(0o600)
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                prompt TEXT NOT NULL, model_id TEXT, workdir TEXT, status TEXT NOT NULL, started TEXT NOT NULL, ended TEXT);
            CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                timestamp TEXT NOT NULL, data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS events_by_run ON events(run_id,seq);
            CREATE INDEX IF NOT EXISTS active_runs ON runs(id) WHERE status IN ('queued','running');
            CREATE INDEX IF NOT EXISTS finished_runs ON runs(ended) WHERE ended IS NOT NULL;
            CREATE TABLE IF NOT EXISTS session_compactions (
                session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
                through_run INTEGER NOT NULL, history TEXT NOT NULL);
        ''')
        columns = {row[1] for row in self.db.execute('PRAGMA table_info(sessions)')}
        if 'project_id' not in columns:
            self.db.execute('ALTER TABLE sessions ADD COLUMN project_id TEXT')
        if 'edited' not in columns:
            self.db.execute('ALTER TABLE sessions ADD COLUMN edited INTEGER NOT NULL DEFAULT 0')
            self.db.execute("UPDATE sessions SET edited=1 WHERE title != '新会话'")
        run_columns = {row[1] for row in self.db.execute('PRAGMA table_info(runs)')}
        if 'agent_mode' not in run_columns:
            self.db.execute("ALTER TABLE runs ADD COLUMN agent_mode TEXT NOT NULL DEFAULT 'react'")
            self.db.execute("UPDATE runs SET agent_mode='plan' WHERE EXISTS (SELECT 1 FROM events WHERE events.run_id=runs.id AND json_extract(events.data, '$.type') IN ('plan_status','plan_created','plan_step'))")
        if 'file_references' not in run_columns:
            self.db.execute("ALTER TABLE runs ADD COLUMN file_references TEXT NOT NULL DEFAULT '[]'")
        if 'task_mode' not in run_columns:
            self.db.execute("ALTER TABLE runs ADD COLUMN task_mode TEXT NOT NULL DEFAULT 'general'")
        self.db.execute('CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, name TEXT NOT NULL)')
        install(self.db)
        self.db.execute('PRAGMA foreign_keys=ON')
        # A process restart cannot resume tasks from the previous process.
        self.db.execute("UPDATE runs SET status='interrupted', ended=? WHERE status IN ('queued','running')", (now(),))
        self.db.commit()

    def close(self):
        self.db.close()

    def projects(self):
        return [dict(zip(('id', 'path', 'name'), row)) for row in self.db.execute('SELECT id,path,name FROM projects ORDER BY name COLLATE NOCASE')]

    def add_project(self, path):
        if not isinstance(path, str) or not path.strip() or len(path) > 4096:
            raise ValueError('项目路径无效')
        try:
            directory = Path(path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            raise ValueError('项目目录不存在') from None
        if not directory.is_dir():
            raise ValueError('项目路径必须是目录')
        project = {'id': uuid.uuid4().hex, 'path': str(directory), 'name': directory.name or str(directory)}
        try:
            with self.db:
                self.db.execute('INSERT INTO projects VALUES (:id,:path,:name)', project)
        except sqlite3.IntegrityError:
            raise ValueError('项目目录已添加') from None
        return project

    def remove_project(self, project_id):
        with self.db:
            if not self.db.execute('DELETE FROM projects WHERE id=?', (project_id,)).rowcount:
                raise KeyError('项目不存在')
            self.db.execute('UPDATE sessions SET project_id=NULL WHERE project_id=?', (project_id,))

    def create_session(self, project_id, *, fresh=False):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if (project_id is not None or not fresh) and not self.db.execute(
                    'SELECT 1 FROM projects WHERE id=?', (project_id,)).fetchone():
                raise KeyError('项目不存在')
            existing = None if fresh else self.db.execute(
                'SELECT id FROM sessions WHERE project_id=? AND edited=0 '
                'AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.session_id=sessions.id) '
                'ORDER BY updated DESC LIMIT 1', (project_id,)).fetchone()
            if existing:
                session_id = existing[0]
            else:
                session_id = uuid.uuid4().hex
                self.db.execute('INSERT INTO sessions (id,title,updated,project_id) VALUES (?,?,?,?)',
                                (session_id, '新会话', now(), project_id))
        return self.get(session_id)

    def list(self, query=''):
        rows = self.db.execute('SELECT id,title,updated,project_id FROM sessions ORDER BY updated DESC').fetchall()
        return [dict(id=i, title=t, updated=u, project_id=p) for i, t, u, p in rows if query.casefold() in t.casefold()]

    def metadata(self, session_id):
        row = self.db.execute('SELECT id,title,updated,project_id FROM sessions WHERE id=?', (session_id,)).fetchone()
        if not row:
            raise KeyError('会话不存在')
        return dict(zip(('id', 'title', 'updated', 'project_id'), row))

    def get(self, session_id):
        result = self._session_runs(session_id)
        for run in result['runs']:
            run['events'] = list(self.events_after(run['id']))
        return result

    async def display(self, session_id):
        # Capture run state and the log boundary together before yielding to writers.
        result = self._session_runs(session_id)
        through = self.db.execute('SELECT coalesce(max(seq),0) FROM events').fetchone()[0]
        return await asyncio.to_thread(load_display, self.path, result, through)

    def _session_runs(self, session_id):
        result = self.metadata(session_id)
        result['context_estimate'] = self.context_estimate(session_id)
        result['runs'] = []
        for run in self.db.execute('SELECT id,prompt,model_id,workdir,status,started,ended,agent_mode,task_mode,file_references FROM runs WHERE session_id=? ORDER BY rowid', (session_id,)):
            item = dict(zip(('id','prompt','model_id','workdir','status','started','ended','agent_mode','task_mode'), run))
            item['file_references'] = json.loads(run[-1])
            result['runs'].append(item)
        return result

    async def run_summaries(self, pairs, *, details=False):
        return await asyncio.to_thread(load_summaries, self.path, pairs, details)

    def task_overview(self):
        columns = 'substr(prompt,1,200), status, started, ended'
        active = self.db.execute(
            f"SELECT {columns} FROM runs WHERE status IN ('queued','running') ORDER BY rowid DESC LIMIT 31"
        ).fetchall()
        recent = self.db.execute(
            f"SELECT {columns} FROM runs WHERE ended IS NOT NULL ORDER BY ended DESC, rowid DESC LIMIT 20"
        ).fetchall()
        fields = ('preview', 'status', 'started', 'ended')
        return dict(active=[dict(zip(fields, row)) for row in active[:30]],
                    recent=[dict(zip(fields, row)) for row in recent], more_active=len(active) > 30)

    def run_status(self, session_id, run_id):
        row = self.db.execute('SELECT status FROM runs WHERE session_id=? AND id=?',
                              (session_id, run_id)).fetchone()
        if not row:
            raise KeyError('任务记录不存在')
        return row[0]

    def archive_batch(self):
        return archive_batch(self.path)

    def events_after(self, run_id, cursor=0):
        for seq, timestamp, event in read_events(self.db, run_id, cursor):
            yield {**event, 'timestamp': timestamp, 'event_seq': seq}

    def start(self, session_id, run_id, prompt, model_id, workdir, agent_mode='react', *, file_references=(), task_mode='general'):
        stamp = now()
        try:
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO sessions (id,title,updated) VALUES (?,?,?)', (session_id, prompt[:40], stamp))
                self.db.execute("UPDATE sessions SET title=? WHERE id=? AND title='新会话' AND NOT EXISTS (SELECT 1 FROM runs WHERE session_id=?)", (prompt[:40], session_id, session_id))
                self.db.execute(
                    'INSERT INTO runs (id,session_id,prompt,model_id,workdir,status,started,agent_mode,task_mode,file_references) VALUES (?,?,?,?,?,?,?,?,?,?)',
                    (run_id, session_id, prompt, model_id, workdir, 'queued', stamp, agent_mode, task_mode,
                     json.dumps(file_references, ensure_ascii=False)))
                self.db.execute('UPDATE sessions SET updated=? WHERE id=?', (stamp, session_id))
        except sqlite3.IntegrityError as exc:
            raise ValueError('任务 ID 已存在') from exc

    def resumable_plan(self, session_id, run_id):
        """Rebuild the latest interrupted plan from its durable events."""
        row = self.db.execute('SELECT rowid FROM runs WHERE id=? AND session_id=?', (run_id, session_id)).fetchone()
        if not row:
            return None
        previous_runs = self.db.execute(
            'SELECT id,prompt,status,workdir,file_references FROM runs WHERE session_id=? AND rowid<? ORDER BY rowid DESC',
            (session_id, row[0]))
        for previous_id, prompt, status, workdir, file_references in previous_runs:
            if status not in ('failed', 'cancelled', 'interrupted'):
                break
            events = (event for _, _, event in read_events(self.db, previous_id))
            references = json.loads(file_references)
            resume = restore_plan(events, with_file_references(prompt, references))
            if resume:
                return {**resume, 'workdir': workdir}
            # A continuation can be interrupted before the executor emits its plan.
            if references or not is_plan_continuation(prompt):
                break
        return None

    def resumable_code_workflow(self, session_id, run_id, workdir):
        """Find workflow state only in the same interrupted task and workspace."""
        previous_runs = self.db.execute(
            'SELECT id,prompt,status,workdir,task_mode,file_references FROM runs '
            'WHERE session_id=? AND rowid < (SELECT rowid FROM runs WHERE id=? AND session_id=?) '
            'ORDER BY rowid DESC', (session_id, run_id, session_id))
        for previous_id, prompt, status, prior_workdir, task_mode, references in previous_runs:
            if (status not in ('failed', 'cancelled', 'interrupted')
                    or prior_workdir != workdir or task_mode != 'code'):
                break
            rows = self.db.execute(
                "SELECT data FROM events WHERE run_id=? AND json_extract(data, '$.type') "
                "IN ('code_workflow_selected','code_command_evidence') ORDER BY seq DESC",
                (previous_id,))
            selection, evidence = None, []
            for (data,) in rows:
                event = json.loads(data)
                if event['type'] == 'code_workflow_selected' and selection is None:
                    selection = {'name': event['name'], 'version': event['version']}
                elif event['type'] == 'code_command_evidence' and len(evidence) < 5:
                    evidence.append({k: v for k, v in event.items() if k not in ('type', 'inherited')})
                if selection and len(evidence) == 5:
                    break
            if selection or evidence:
                return {**(selection or {}), 'evidence': list(reversed(evidence))}
            if json.loads(references) or not is_plan_continuation(prompt):
                break
        return None

    def workspace_files(self, session_id, run_id):
        row = self.db.execute(
            "SELECT runs.workdir, events.data FROM runs JOIN events ON events.run_id=runs.id "
            "WHERE runs.session_id=? AND runs.id=? AND json_extract(events.data, '$.type')='workspace_files' "
            "ORDER BY events.seq DESC LIMIT 1", (session_id, run_id)).fetchone()
        if row:
            return row[0], {item['path']: item for item in json.loads(row[1])['files'] if item.get('version')}
        raise KeyError('文件不在任务记录中')

    def workspace_file(self, session_id, run_id, path):
        workdir, files = self.workspace_files(session_id, run_id)
        if path in files:
            return workdir, files[path]
        raise KeyError('文件不在任务记录中')

    def history_before(self, session_id, run_id, limit=None):
        """Restore prior turns and completed ReAct rounds, excluding this run."""
        row = self.db.execute('SELECT rowid FROM runs WHERE id=? AND session_id=?',
                              (run_id, session_id)).fetchone()
        if row is None:
            raise KeyError('任务不存在')
        return self._history_through(session_id, row[0] - 1, limit)

    def compaction_source(self, session_id):
        """Snapshot a cutoff and its effective model history without creating a turn."""
        self.metadata(session_id)
        through, = self.db.execute('SELECT MAX(rowid) FROM runs WHERE session_id=?', (session_id,)).fetchone()
        return through, self._history_through(session_id, through) if through is not None else []

    def save_compaction(self, session_id, through_run, history):
        with self.db:
            self.db.execute(
                'INSERT INTO session_compactions VALUES (?,?,?) ON CONFLICT(session_id) '
                'DO UPDATE SET through_run=excluded.through_run, history=excluded.history',
                (session_id, through_run, json.dumps(history, ensure_ascii=False)))

    def context_estimate(self, session_id):
        """压缩检查点的 token 估算，仅当它比最近一次主 Agent 用量更新时返回。"""
        checkpoint = self.db.execute(
            'SELECT through_run,history FROM session_compactions WHERE session_id=?', (session_id,)).fetchone()
        if not checkpoint:
            return None
        through, history = checkpoint
        # 检查点之后一旦有真实的主 Agent 调用，服务端上报的用量就更可信，交还给前端使用。
        newer = self.db.execute(
            "SELECT 1 FROM events e JOIN runs r ON r.id=e.run_id "
            "WHERE r.session_id=? AND r.rowid>? AND json_extract(e.data,'$.type')='model_usage' "
            "AND json_extract(e.data,'$.scope') IS NULL LIMIT 1", (session_id, through)).fetchone()
        if newer:
            return None
        return {'tokens': estimate_tokens(json.loads(history)), 'through_run': through}

    def _history_through(self, session_id, through_run, limit=None):
        if limit is not None and limit < 2:
            return []
        checkpoint_row = self.db.execute(
            'SELECT through_run,history FROM session_compactions WHERE session_id=? AND through_run<=?',
            (session_id, through_run)).fetchone()
        cutoff, history = (checkpoint_row[0], json.loads(checkpoint_row[1])) if checkpoint_row else (0, [])
        runs = self.db.execute(
            "SELECT id,prompt,status,file_references FROM runs WHERE session_id=? AND rowid BETWEEN ? AND ? "
            "AND status NOT IN ('queued', 'running') ORDER BY rowid",
            (session_id, cutoff + 1, through_run)).fetchall()
        if limit is not None:
            runs = runs[-(limit // 2):]
        # A round checkpoint already contains the preceding conversation. Walk
        # backwards and stop there instead of rebuilding every superseded snapshot.
        tail = []
        for previous_id, prompt, status, references in reversed(runs):
            checkpoint = compacted = response = None
            checkpoint_iteration = 0
            fragments = []
            for _, _, event in read_events(self.db, previous_id, reverse=True):
                kind = event.get('type')
                if kind == 'round_checkpoint' and not event.get('step_id') and isinstance(event.get('messages'), list):
                    checkpoint = event['messages']
                    checkpoint_iteration = event.get('iteration', 0)
                    break
                if (status == 'completed' and compacted is None and kind == 'context_compacted'
                        and isinstance(event.get('history'), list)):
                    compacted = event['history']
                if kind == 'response' and response is None and isinstance(event.get('content'), str):
                    response = event['content']
                if (response is None and kind == 'model_delta' and event.get('kind') == 'content'
                        and isinstance(event.get('content'), str) and isinstance(event.get('iteration'), int)):
                    fragments.append((event['iteration'], event['content']))
            if response is None:
                partial = ''.join(text for iteration, text in reversed(fragments) if iteration > checkpoint_iteration)
                reason = '任务已中断，以下内容可能不完整。' if status == 'interrupted' else (
                    '任务已由用户停止，以下内容可能不完整。' if status == 'cancelled' else '任务执行失败，以下内容可能不完整。')
                response = reason + ('\n' + partial if partial else '')
            tail.append({'role': 'assistant', 'content': response})
            if checkpoint is not None:
                history = checkpoint
                break
            tail.append({'role': 'user', 'content': with_file_references(prompt, json.loads(references))})
            if compacted is not None:
                history = compacted
                break
        history.extend(reversed(tail))
        return history

    def event(self, run_id, event):
        return self.append_event(run_id, event)[0]

    def append_event(self, run_id, event):
        stamp = now()
        state = {'started': 'running', 'response': 'completed', 'error': 'failed', 'cancelled': 'cancelled',
                 'interrupted': 'interrupted'}.get(event.get('type'))
        with self.db:
            seq = self.db.execute('INSERT INTO events(run_id,timestamp,data) VALUES (?,?,?)',
                                  (run_id, stamp, json.dumps(event, ensure_ascii=False))).lastrowid
            if event.get('type') == 'run_settings_changed' and 'task_mode' in event:
                self.db.execute('UPDATE runs SET task_mode=?,model_id=? WHERE id=?',
                                (event['task_mode'], event['model_id'], run_id))
            if state:
                self.db.execute('UPDATE runs SET status=?,ended=? WHERE id=?', (state, stamp if state != 'running' else None, run_id))
            self.db.execute('UPDATE sessions SET updated=? WHERE id=(SELECT session_id FROM runs WHERE id=?)', (stamp, run_id))
        return stamp, seq

    def rename(self, session_id, title):
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            raise ValueError('会话名称应为 1 至 120 个字符')
        with self.db:
            if not self.db.execute('UPDATE sessions SET title=?,updated=?,edited=1 WHERE id=?', (title.strip(), now(), session_id)).rowcount:
                raise KeyError('会话不存在')

    def delete(self, session_id):
        with self.db:
            if not self.db.execute('DELETE FROM sessions WHERE id=?', (session_id,)).rowcount:
                raise KeyError('会话不存在')

    def clear_history(self, session_id):
        with self.db:
            if not self.db.execute('UPDATE sessions SET updated=? WHERE id=?', (now(), session_id)).rowcount:
                raise KeyError('会话不存在')
            self.db.execute('DELETE FROM session_compactions WHERE session_id=?', (session_id,))
            self.db.execute('DELETE FROM runs WHERE session_id=?', (session_id,))


class SessionPlugin(Plugin):
    name = 'session'
    provides = ('session.store',)

    def setup(self, ctx):
        ctx.provide('session.store', SessionStore)
