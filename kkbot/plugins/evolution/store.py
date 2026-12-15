"""Durable state for queue entries, attempts and immutable candidates."""
import fcntl
import sqlite3
from pathlib import Path

ACTIVE = ('running', 'waiting')
TASK_COLUMNS = frozenset({'status', 'message', 'feedback', 'parent_version', 'position'})


class EvolutionStore:
    def __init__(self, directory):
        path = Path(directory) / 'queue.sqlite3'
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.owner = (path.parent / 'queue.lock').open('a+b')
        try:
            fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.owner.close()
            raise RuntimeError('这个 KKBot 数据目录已运行自我进化服务') from None
        self.db = sqlite3.connect(path)
        path.chmod(0o600)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS preferences (
                singleton INTEGER PRIMARY KEY CHECK (singleton=1),
                enabled INTEGER NOT NULL, paused INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO preferences VALUES (1,0,0);
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL,
                criteria TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
                status TEXT NOT NULL, position INTEGER NOT NULL, directory TEXT NOT NULL,
                branch TEXT, base TEXT, parent_task TEXT REFERENCES tasks(id),
                parent_version INTEGER, feedback TEXT, message TEXT, created_at TEXT NOT NULL,
                execution_mode TEXT NOT NULL DEFAULT 'safe'
            );
            CREATE INDEX IF NOT EXISTS evolution_queue_order ON tasks(status,position);
            CREATE TABLE IF NOT EXISTS attempts (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                session_id TEXT NOT NULL, directory TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS versions (
                task_id TEXT REFERENCES tasks(id), number INTEGER, parent INTEGER,
                base TEXT NOT NULL, "commit" TEXT NOT NULL, summary TEXT NOT NULL,
                attempt_id TEXT REFERENCES attempts(id), status TEXT NOT NULL,
                accepted TEXT, reverted TEXT, created_at TEXT NOT NULL,
                PRIMARY KEY (task_id,number)
            );
            CREATE TABLE IF NOT EXISTS goals (
                id TEXT PRIMARY KEY, direction TEXT NOT NULL REFERENCES tasks(id),
                title TEXT NOT NULL, description TEXT NOT NULL, criteria TEXT NOT NULL,
                batch TEXT REFERENCES tasks(id)
            );
            CREATE INDEX IF NOT EXISTS goal_direction ON goals(direction);
            CREATE TABLE IF NOT EXISTS verification_plans (
                attempt TEXT PRIMARY KEY REFERENCES attempts(id), tests TEXT NOT NULL, steps TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stages (
                attempt TEXT REFERENCES attempts(id), name TEXT, status TEXT NOT NULL,
                content TEXT NOT NULL, screenshot TEXT, PRIMARY KEY(attempt,name)
            );
            CREATE TABLE IF NOT EXISTS operations (
                task_id TEXT NOT NULL, version INTEGER NOT NULL, action TEXT NOT NULL,
                marker TEXT NOT NULL, integration_number INTEGER, result TEXT,
                PRIMARY KEY(task_id,version,action)
            );
        """)
        with self.db:
            columns = {row[1] for row in self.db.execute('PRAGMA table_info(tasks)')}
            if 'direction' not in columns:
                self.db.execute('ALTER TABLE tasks ADD COLUMN direction TEXT REFERENCES tasks(id)')
            if 'status_revision' not in columns:
                self.db.execute('ALTER TABLE tasks ADD COLUMN status_revision INTEGER NOT NULL DEFAULT 0')
            # A retry may return to the same status between two indicator polls.
            self.db.execute('''CREATE TRIGGER IF NOT EXISTS evolution_status_revision
                AFTER UPDATE OF status ON tasks WHEN NEW.status != OLD.status
                BEGIN
                    UPDATE tasks SET status_revision = OLD.status_revision + 1 WHERE id = NEW.id;
                END''')
            self.db.execute("UPDATE stages SET status='interrupted' WHERE status='running'")
            self.db.execute("UPDATE tasks SET status='interrupted',message='服务已重启，查看上次记录后可重新运行' WHERE status IN ('running','waiting')")

    def close(self):
        try:
            self.db.close()
        finally:
            self.owner.close()

    def rows(self, sql, args=()):
        return [dict(row) for row in self.db.execute(sql, args)]

    def task(self, task_id):
        rows = self.rows('SELECT * FROM tasks WHERE id=?', (task_id,))
        if not rows:
            raise KeyError('任务不存在')
        return rows[0]

    def version(self, task_id, number):
        rows = self.rows('SELECT * FROM versions WHERE task_id=? AND number=?', (task_id, number))
        if not rows:
            raise KeyError('版本不存在')
        return rows[0]

    def list(self, *, compact=False):
        if not compact:
            return self.rows('SELECT * FROM tasks ORDER BY position')
        return self.rows("""SELECT t.id, t.title, t.source, t.status, t.parent_task, t.kind, t.direction, t.parent_version,
                            CASE WHEN t.status='running' THEN t.message END AS message,
                            (SELECT count(*) FROM versions v WHERE v.task_id=t.id) AS version_count
                            FROM tasks t ORDER BY position""")

    def next_position(self):
        return self.db.execute('SELECT coalesce(max(position),0)+1 FROM tasks').fetchone()[0]

    def next_version(self, task_id):
        return self.db.execute('SELECT coalesce(max(number),0)+1 FROM versions WHERE task_id=?', (task_id,)).fetchone()[0]

    def update(self, task_id, **changes):
        assert changes.keys() <= TASK_COLUMNS
        with self.db:
            self.db.execute('UPDATE tasks SET ' + ','.join(f'{key}=?' for key in changes) + ' WHERE id=?',
                            (*changes.values(), task_id))
