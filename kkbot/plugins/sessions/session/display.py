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
