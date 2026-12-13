"""Lossless cold storage for immutable streams and internal snapshots."""
import json
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime, timedelta, timezone

BATCH = 512
INTERNAL = ('round_checkpoint', 'plan_step_report')
MARKER = '{"type":"archive_v1"}'


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS event_blocks (
        seq INTEGER PRIMARY KEY REFERENCES events(seq) ON DELETE CASCADE,
        internal INTEGER NOT NULL, payload BLOB NOT NULL)''')
    if 'archive_cursor' not in {r[1] for r in db.execute('PRAGMA table_info(runs)')}:
        db.execute('ALTER TABLE runs ADD COLUMN archive_cursor INTEGER NOT NULL DEFAULT 0')


def blocks(rows):
    """Only consecutive deltas share a block. Keep searchable event types in place."""
    group = []
    for row in rows:
        kind = json.loads(row[2]).get('type')
        if kind == 'model_delta':
            group.append(row)
            continue
        if group:
            yield False, group
            group = []
        if kind in INTERNAL and len(row[2]) >= 512:
            yield True, [row]
    if group:
        yield False, group


def archive_batch(path):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=.25)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        candidate = db.execute(
            "SELECT id,archive_cursor,ended FROM runs WHERE status IN ('completed','failed','cancelled','interrupted') "
            "AND ended<? AND archive_cursor>=0 ORDER BY ended LIMIT 1", (cutoff,)).fetchone()
        if not candidate:
            return False
        run, cursor, ended = candidate
        rows = []
        size = 0
        for row in db.execute('SELECT seq,timestamp,data FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT ?',
                              (run, cursor, BATCH)):
            rows.append(row)
            size += len(row[2])
            if size >= 2_000_000:
                break
        # Compress before taking a write lock. A competing worker or deletion
        # invalidates the cursor; in that case the entire batch is discarded.
        packed = []
        for internal, group in blocks(rows):
            if len(group) == 1 and len(group[0][2]) < 512:
                continue
            raw = json.dumps(group, ensure_ascii=False, separators=(',', ':')).encode()
            payload = zlib.compress(raw, level=3)
            if len(payload) + 128 < len(raw):
                packed.append((group[0][0], group[-1][0], internal, payload))
        with db:
            changed = db.execute(
                'UPDATE runs SET archive_cursor=? WHERE id=? AND archive_cursor=? AND ended=?',
                (rows[-1][0] if rows else -1, run, cursor, ended))
            if not changed.rowcount:
                return True
            for first, last, internal, payload in packed:
                db.execute('DELETE FROM events WHERE run_id=? AND seq>=? AND seq<?', (run, first, last))
                db.execute('UPDATE events SET data=? WHERE seq=? AND run_id=?', (MARKER, last, run))
                db.execute('INSERT INTO event_blocks VALUES (?,?,?)', (last, internal, payload))
        return True


def read_events(db, run, after=0, through=2**63-1, *, reverse=False, display=False):
    """Seek by the final sequence of each block, including cursors inside a block."""
    order = 'DESC' if reverse else 'ASC'
    while after < through:
        rows = db.execute(f'''
            SELECT e.seq,e.timestamp,e.data,b.internal,
                   CASE WHEN b.internal=1 AND ? THEN NULL ELSE b.payload END
            FROM events e LEFT JOIN event_blocks b ON b.seq=e.seq
            WHERE e.run_id=? AND e.seq>? AND e.seq<=? ORDER BY e.seq {order} LIMIT ?
        ''', (display, run, after, through, 32 if reverse else BATCH)).fetchall()
        if not rows:
            break
        for seq, stamp, data, internal, payload in rows:
            if data != MARKER:
                yield seq, stamp, json.loads(data)
            elif not (display and internal):
                if payload is None:
                    raise ValueError('归档事件块缺失')
                items = json.loads(zlib.decompress(payload))
                for original, timestamp, raw in reversed(items) if reverse else items:
                    if after < original <= through:
                        yield original, timestamp, json.loads(raw)
        if reverse:
            through = rows[-1][0] - 1
        else:
            after = rows[-1][0]
