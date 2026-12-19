"""Computer identity and persistent device grants, opened only on opt-in."""
import datetime as dt
import hmac
import os
import sqlite3
import ssl
import time
from hashlib import sha256

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec

from ...base import BuiltinPlugin

DEVICES = 'mobile.devices'
PERMISSIONS = ('approval', 'files', 'knowledge', 'directory', 'workspace_read', 'tasks', 'schedules',
               'run_options', 'workspaces', 'knowledge_import', 'auto_run')


class Devices:
    def __init__(self, root):
        self.root = root
        self._db = None

    @property
    def db(self):
        if self._db is None:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            db = sqlite3.connect(self.root / 'devices.db')
            db.row_factory = sqlite3.Row
            db.executescript('''
                CREATE TABLE IF NOT EXISTS transport_settings (
                    id INTEGER PRIMARY KEY CHECK(id=1), host TEXT NOT NULL, fallback TEXT);
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY, name TEXT, session TEXT, stop INTEGER, seen INTEGER);
                CREATE TABLE IF NOT EXISTS submissions (
                    device TEXT, message TEXT, digest TEXT, run TEXT, PRIMARY KEY(device,message));
            ''')
            columns = {row[1] for row in db.execute('PRAGMA table_info(devices)')}
            for field in PERMISSIONS:
                if field not in columns:
                    db.execute(f'ALTER TABLE devices ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0')
            with db:
                if 'session' not in {row[1] for row in db.execute('PRAGMA table_info(submissions)')}:
                    db.execute('ALTER TABLE submissions ADD COLUMN session TEXT')
                    db.execute('UPDATE submissions SET session=(SELECT session FROM devices WHERE id=device)')
                db.execute('CREATE INDEX IF NOT EXISTS by_thread ON submissions(device,session)')
            self._db = db
        return self._db

    def close(self):
        if self._db:
            self._db.close()
            self._db = None

    def transport_settings(self):
        if (self.root / 'devices.db').exists():
            return self.db.execute('SELECT host, fallback FROM transport_settings WHERE id=1').fetchone()

    def save_transport(self, host=None, fallback=None):
        with self.db:
            self.db.execute('DELETE FROM transport_settings')
            if host:
                self.db.execute('INSERT INTO transport_settings VALUES (1,?,?)', (host, fallback))

    def grant(self, key):
        return self.db.execute('SELECT * FROM devices WHERE id=?', (key,)).fetchone()

    def bind(self, key, name, stop):
        with self.db:
            self.db.execute('INSERT INTO devices(id,name,session,stop,seen) VALUES (?,?,NULL,?,?)', (key, name, stop, int(time.time())))

    def set_approval(self, key, enabled):
        self.set_permission(key, 'approval', enabled)

    def set_permission(self, key, field, enabled):
        if field not in PERMISSIONS or not isinstance(key, str) or type(enabled) is not bool:
            raise ValueError
        with self.db:
            if not self.db.execute(f'UPDATE devices SET {field}=? WHERE id=?', (enabled, key)).rowcount:
                raise ValueError

    def seen(self, key):
        with self.db:
            self.db.execute('UPDATE devices SET seen=? WHERE id=?', (int(time.time()), key))

    def entries(self, online):
        if not (self.root / 'devices.db').exists():
            return []
        columns = ','.join(('id', 'name', 'stop', 'seen', *PERMISSIONS))
        return [dict(row, online=row['id'] in online)
                for row in self.db.execute(f'SELECT {columns} FROM devices')]

    def submission(self, key, message):
        return self.db.execute('SELECT * FROM submissions WHERE device=? AND message=?',
                               (key, message)).fetchone()

    def threads(self, key, before):
        # SQLite selects the row associated with the single max() in each group.
        return self.db.execute("""
            SELECT session,message,run,max(rowid) AS pos FROM submissions
            WHERE device=? GROUP BY session HAVING pos<? ORDER BY pos DESC LIMIT 31
        """, (key, before)).fetchall()

    def page(self, key, session, before):
        return self.db.execute("""
            SELECT session,message,run,rowid AS pos FROM submissions
            WHERE device=? AND session=? AND rowid<? ORDER BY rowid DESC LIMIT 11
        """, (key, session, before)).fetchall()

    def reserve(self, key, session, message, digest, run):
        with self.db:
            self.db.execute('UPDATE devices SET session=? WHERE id=?', (session, key))
            self.db.execute('INSERT INTO submissions(device,message,digest,run,session) VALUES (?,?,?,?,?)',
                            (key, message, digest, run, session))

    def revoke(self, key):
        with self.db:
            self.db.execute('DELETE FROM devices WHERE id=?', (key,))
            self.db.execute('DELETE FROM submissions WHERE device=?', (key,))

    def route_secret(self, key):
        # Different keys per grant. The relay sees only the hash of this capability.
        material = (self.root / 'identity.pem').read_bytes()
        return hmac.digest(material, b'kkbot/rtc/1/' + bytes.fromhex(key), 'sha256')

    def identity(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.root / 'identity.pem'
        if not path.exists():
            key = ec.generate_private_key(ec.SECP256R1())
            now = dt.datetime.now(dt.timezone.utc)
            name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'KKBot LAN')])
            cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                    .public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(now - dt.timedelta(minutes=5))
                    .not_valid_after(now + dt.timedelta(days=3650)).sign(key, hashes.SHA256()))
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
                f.write(cert.public_bytes(ser.Encoding.PEM))
                f.write(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(path)
        cert = x509.load_pem_x509_certificate(path.read_bytes())
        return context, sha256(cert.public_bytes(ser.Encoding.DER)).hexdigest()


class DevicesPlugin(BuiltinPlugin):
    name = 'mobile-devices'
    provides = (DEVICES,)

    def __init__(self, config, *, data_dir):
        super().__init__(config)
        self.devices = Devices(data_dir / 'connectivity')

    def setup(self, ctx):
        ctx.provide(DEVICES, self.devices)
        ctx.effect(self.devices.close)


Plugin = DevicesPlugin
