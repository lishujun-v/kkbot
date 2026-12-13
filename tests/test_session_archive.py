import asyncio
import json
import sqlite3

import pytest

from kkbot.plugins.sessions.session import SessionStore
from kkbot.plugins.sessions.session.blocks import read_events


def test_archive_preserves_replay_cursor_history_and_cleanup(tmp_path):
    store = SessionStore(tmp_path)
    try:
        store.start('s', 'cold', 'question', None, '')
        store.start('s', 'live', 'new', None, '')
        store.event('live', {'type': 'started'})
        checkpoint = [{'role': 'user', 'content': '文字' * 2000}]
        store.event('cold', {'type': 'round_checkpoint', 'iteration': 1, 'messages': checkpoint})
        delta = {'type': 'model_delta', 'kind': 'content', 'iteration': 2, 'content': '你好'}
        with store.db:
            for i in range(1150):
                store.db.execute('INSERT INTO events(run_id,timestamp,data) VALUES (?,?,?)',
                                 ('live' if i == 23 else 'cold', str(i), json.dumps(delta)))
        store.event('cold', {'type': 'cancelled'})
        before = store.get('s')
        display = asyncio.run(store.display('s'))
        history = store.history_before('s', 'live')
        assert not store.archive_batch()
        with store.db:
            store.db.execute("UPDATE runs SET ended='2000-01-01' WHERE id='cold'")
        events = before['runs'][0]['events']
        assert store.archive_batch()
        assert list(store.events_after('cold')) == events
        while store.archive_batch():
            pass
        assert store.db.execute('SELECT count(*) FROM event_blocks').fetchone()[0] >= 4
        assert store.db.execute('SELECT count(*) FROM events').fetchone()[0] < 15
        assert store.history_before('s', 'live') == history
        assert asyncio.run(store.display('s'))['runs'][0]['events'] == display['runs'][0]['events']
        assert list(store.events_after('live')) == before['runs'][1]['events']
        assert list(store.events_after('cold', events[300]['event_seq'])) == events[301:]
        assert [i for i, _, _ in read_events(store.db, 'cold', reverse=True)] == [e['event_seq'] for e in reversed(events)]
        store.close()
        store = SessionStore(tmp_path)
        assert list(store.events_after('cold')) == events
        store.delete('s')
        assert store.db.execute('SELECT count(*) FROM event_blocks').fetchone()[0] == 0
    finally:
        store.close()


def test_archive_transaction_rolls_back_on_failure(tmp_path):
    store = SessionStore(tmp_path)
    try:
        store.start('s', 'r', 'question', None, '')
        store.event('r', {'type': 'round_checkpoint', 'messages': ['x' * 5000]})
        store.event('r', {'type': 'response', 'content': 'ok'})
        with store.db:
            store.db.execute("UPDATE runs SET ended='2000-01-01'")
            store.db.execute("CREATE TRIGGER fail BEFORE INSERT ON event_blocks BEGIN SELECT RAISE(ABORT, 'fail'); END")
        before = store.get('s')
        with pytest.raises(sqlite3.IntegrityError):
            store.archive_batch()
        assert store.get('s') == before
        assert store.db.execute('SELECT archive_cursor FROM runs').fetchone()[0] == 0
    finally:
        store.close()
