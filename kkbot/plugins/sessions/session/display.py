"""Compact browser replay. The durable event log and WebSocket cursors stay intact."""
import sqlite3
from contextlib import closing

from .blocks import read_events


def display_events(db, run_id, through):
    pending = None
    chunks = []
    for cursor, stamp, event in read_events(db, run_id, through=through, display=True):
        kind = event.get('type')
        if kind in ('round_checkpoint', 'plan_step_report'):
            continue
        if kind == 'plan_created':
            event.pop('progress', None)
        if kind == 'model_delta' and event.get('kind') in ('thinking', 'content') and isinstance(event.get('content'), str):
            text = event.pop('content')
            if pending != event:
                if pending is not None:
                    yield {**pending, 'content': ''.join(chunks), 'timestamp': start, 'event_seq': last}
                pending, start, chunks = event, stamp, []
            last = cursor
            chunks.append(text)
            continue
        if pending is not None:
            yield {**pending, 'content': ''.join(chunks), 'timestamp': start, 'event_seq': last}
            pending, chunks = None, []
        yield {**event, 'timestamp': stamp, 'event_seq': cursor}
    if pending is not None:
        yield {**pending, 'content': ''.join(chunks), 'timestamp': start, 'event_seq': last}


def load_display(path, session, through):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        for run in session['runs']:
            run['events'] = list(display_events(db, run['id'], through))
    return session


def load_summaries(path, pairs, details):
    """Read one bounded page without inflating archived checkpoints or deltas."""
    result = {}
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        for session, run in pairs:
            row = db.execute("""
                SELECT r.prompt,r.status,r.started,s.title FROM runs r
                JOIN sessions s ON s.id=r.session_id WHERE s.id=? AND r.id=?
            """, (session, run)).fetchone()
            if not row:
                continue
            result[run] = dict(prompt=row[0], status=row[1], started=row[2], title=row[3])
            if details:
                events = db.execute("""
                    SELECT json_extract(data,'$.type'), json_extract(data,'$.tool'),
                           CASE WHEN json_extract(data,'$.type')='response'
                                THEN substr(json_extract(data,'$.content'),1,32001) END,
                           json_type(data,'$.content.error')
                    FROM events WHERE run_id=? AND json_extract(data,'$.type')
                    IN ('response','tool_start','tool_result') ORDER BY seq DESC LIMIT 81
                """, (run,))
                result[run]['events'] = [dict(type=k, tool=t, text=v, failed=e not in (None, 'null'))
                                         for k, t, v, e in reversed(events.fetchall())]
    return result
