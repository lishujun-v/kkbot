"""Persistent storage for sandboxed KKApps documents."""
import hashlib
import hmac
import json
import secrets
import sqlite3
from contextlib import closing

from .catalog import APP_ID

LIMIT = 5 * 1024 * 1024


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8', 'backslashreplace')


class AppStorage:
    def __init__(self, directory):
        self.directory = directory
        self.secret = secrets.token_bytes(32)

    def token(self, app_id):
        return hmac.new(self.secret, app_id.encode('ascii'), hashlib.sha256).hexdigest()

    def authorized(self, app_id, token):
        return (len(app_id) <= 128 and APP_ID.fullmatch(app_id)
                and isinstance(token, str) and token.isascii()
                and hmac.compare_digest(self.token(app_id), token))

    def connect(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        connection = sqlite3.connect(self.directory / 'storage.sqlite3')
        try:
            connection.execute('CREATE TABLE IF NOT EXISTS storage (app_id TEXT PRIMARY KEY, data BLOB NOT NULL)')
        except BaseException:
            connection.close()
            raise
        return connection

    def read(self, app_id):
        with closing(self.connect()) as connection:
            return self._read(connection, app_id)

    @staticmethod
    def _read(connection, app_id):
        row = connection.execute('SELECT data FROM storage WHERE app_id = ?', (app_id,)).fetchone()
        return json.loads(row[0]) if row else {}

    def change(self, app_id, operation, key, value):
        with closing(self.connect()) as connection, connection:
            connection.execute('BEGIN IMMEDIATE')
            current = self._read(connection, app_id)
            if operation == 'set':
                current[key] = value
            elif operation == 'remove':
                current.pop(key, None)
            else:
                current.clear()
            data = encode(current)
            if len(data) > LIMIT:
                return False
            if current:
                connection.execute('INSERT OR REPLACE INTO storage VALUES (?, ?)', (app_id, data))
            else:
                connection.execute('DELETE FROM storage WHERE app_id = ?', (app_id,))
            return True
