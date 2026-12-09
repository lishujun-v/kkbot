"""Persist one current snapshot per discussion, without a transcript."""
import json
import sqlite3


class DiscussionStore:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS discussions (
                id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, snapshot TEXT NOT NULL
            )
        ''')

    def save(self, discussion):
        with self.db:
            self.db.execute('''
                INSERT INTO discussions VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, snapshot=excluded.snapshot
            ''', (discussion['id'], discussion['updated_at'], json.dumps(discussion, ensure_ascii=False)))

    def get(self, discussion_id):
        row = self.db.execute('SELECT snapshot FROM discussions WHERE id = ?', (discussion_id,)).fetchone()
        if row is None:
            raise KeyError(discussion_id)
        return json.loads(row[0])

    def summaries(self):
        return [
            dict(zip(('id', 'topic', 'status', 'updated_at'), row))
            for row in self.db.execute("""
                SELECT id, json_extract(snapshot, '$.topic'), json_extract(snapshot, '$.status'), updated_at
                FROM discussions ORDER BY updated_at DESC, id DESC
            """)
        ]

    def active(self):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT snapshot FROM discussions WHERE json_extract(snapshot, '$.status') = 'running'"
        )]

    def close(self):
        self.db.close()
