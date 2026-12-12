"""Persistent nodes and directed relations for objective knowledge."""
import os
import sqlite3
from contextlib import closing, suppress

DATABASE = 'knowledge.sqlite3'
MAX_CONTENT = 3000
MAX_PAGE_SIZE = 10
PREVIEW_LENGTH = 180
SCHEMA_VERSION = 1

SCHEMA = (
    """CREATE TABLE nodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'fact',
        project TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        UNIQUE(project, content)
    )""",
    """CREATE TABLE edges (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
        target_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
        relation TEXT NOT NULL,
        CHECK(source_id <> target_id),
        UNIQUE(source_id, target_id, relation)
    )""",
    'CREATE INDEX nodes_by_category ON nodes(category, id)',
    'CREATE INDEX nodes_by_project ON nodes(project, id)',
    'CREATE INDEX edges_by_source ON edges(source_id, id)',
    'CREATE INDEX edges_by_target ON edges(target_id, id)',
)


def _legacy_entries(path):
    """Import top-level bullets and preserve other Markdown as separate notes."""
    try:
        with path.open(encoding='utf-8') as stream:
            entry = []
            for line in stream:
                line = line.rstrip('\n')
                if not line.strip() or line.startswith(('- ', '* ', '+ ')):
                    if entry:
                        yield '\n'.join(entry).strip()
                    entry = []
                    if line.strip():
                        entry.append(line[2:])
                else:
                    entry.append(line)
            if entry:
                yield '\n'.join(entry).strip()
    except FileNotFoundError:
        return


def _connect(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / DATABASE
    with suppress(FileExistsError):
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
            with db:
                db.execute('BEGIN IMMEDIATE')
                version = db.execute('PRAGMA user_version').fetchone()[0]
                if version == 0:
                    for statement in SCHEMA:
                        db.execute(statement)
                    db.executemany(
                        'INSERT INTO nodes(content) VALUES (?) ON CONFLICT(project, content) DO NOTHING',
                        ((entry,) for entry in _legacy_entries(directory / 'KNOWLEDGE.md') if entry),
                    )
                    db.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')
                elif version != SCHEMA_VERSION:
                    raise ValueError('Unsupported knowledge database version.')
        return db
    except BaseException:
        db.close()
        raise


def _text(value):
    value = value.strip()
    if not value or '\x00' in value:
        raise ValueError('Knowledge text must be non-empty and contain no NUL characters.')
    return value


def _node(db, node_id=None, old_text=None):
    if node_id is not None:
        row = db.execute('SELECT * FROM nodes WHERE id = ?', (node_id,)).fetchone()
        if row is None:
            raise ValueError(f'Knowledge node {node_id} was not found.')
        return row
    rows = db.execute('SELECT * FROM nodes WHERE content = ? LIMIT 2', (_text(old_text),)).fetchall()
    if len(rows) != 1:
        raise ValueError('Expected one exact matching knowledge entry. Search and use its node ID.')
    return rows[0]


def _page(rows, limit, cursor_field='id'):
    return {
        'entries': [dict(row) for row in rows[:limit]],
        'next_after': rows[limit - 1][cursor_field] if len(rows) > limit else None,
    }


def _browse(db, *, query=None, category=None, project=None, after=0, limit=5):
    conditions = ['id > ?']
    args = [after]
    if category is not None:
        conditions.append('category = ?')
        args.append(category.strip())
    if project is not None:
        conditions.append('project = ?')
        args.append(project.strip())
    if query is not None:
        for term in dict.fromkeys(_text(query).split()):
            conditions.append('instr(lower(content), lower(?)) > 0')
            args.append(term)
    where = ' AND '.join(conditions)
    rows = db.execute(
        f"""SELECT id, substr(content, 1, ?) AS preview, length(content) > ? AS truncated,
                   category, project FROM nodes WHERE {where} ORDER BY id LIMIT ?""",
        (PREVIEW_LENGTH, PREVIEW_LENGTH, *args, limit + 1),
    ).fetchall()
    return _page(rows, limit)


def _neighbors(db, *, node_id, after=0, limit=5):
    _node(db, node_id)
    rows = db.execute(
        """SELECT e.id AS edge_id, e.source_id, e.target_id, e.relation,
                  n.id, substr(n.content, 1, ?) AS preview, length(n.content) > ? AS truncated,
                  n.category, n.project
           FROM edges e
           JOIN nodes n ON n.id = CASE WHEN e.source_id = ? THEN e.target_id ELSE e.source_id END
           WHERE (e.source_id = ? OR e.target_id = ?) AND e.id > ?
           ORDER BY e.id LIMIT ?""",
        (PREVIEW_LENGTH, PREVIEW_LENGTH, node_id, node_id, node_id, after, limit + 1),
    ).fetchall()
    return _page(rows, limit, 'edge_id')


def knowledge_overview(directory):
    """Return a bounded reading view of recent nodes and their actual edges."""
    limit = 60
    with closing(_connect(directory)) as db, db:
        db.execute('BEGIN')
        nodes = db.execute(
            '''SELECT id, substr(content, 1, ?) AS preview, category, project
               FROM nodes ORDER BY id DESC LIMIT ?''', (PREVIEW_LENGTH, limit + 1),
        ).fetchall()
        ids = [row['id'] for row in nodes[:limit]]
        marks = ','.join('?' for _ in ids)
        edges = db.execute(
            f'''SELECT * FROM edges WHERE source_id IN ({marks}) AND target_id IN ({marks})
                ORDER BY id DESC LIMIT 241''', (*ids, *ids),
        ).fetchall() if ids else []
        return {'entries': [dict(row) for row in nodes[:limit]],
                'edges': [dict(row) for row in edges[:240]],
                'partial': len(nodes) > limit or len(edges) > 240}


def knowledge_detail(directory, node_id, *, after=0):
    """Read the selected note and a page of its relations in one snapshot."""
    with closing(_connect(directory)) as db, db:
        db.execute('BEGIN')
        node = db.execute('SELECT * FROM nodes WHERE id = ?', (node_id,)).fetchone()
        if node is None:
            raise KeyError(node_id)
        return {'node': dict(node), **_neighbors(db, node_id=node_id, after=after, limit=24)}


def knowledge_filters(directory):
    with closing(_connect(directory)) as db:
        return {field: [row[0] for row in db.execute(
            f"SELECT DISTINCT {field} FROM nodes WHERE {field} <> '' ORDER BY {field} LIMIT 100",
        )] for field in ('category', 'project')}


def _write_node(db, action, *, node_id=None, old_text=None, content=None,
                category=None, project=None, source=None):
    if action == 'add':
        content = _text(content)
        project = (project or '').strip()
        cursor = db.execute(
            """INSERT INTO nodes(content, category, project, source) VALUES (?, ?, ?, ?)
               ON CONFLICT(project, content) DO NOTHING""",
            (content, _text(category) if category is not None else 'fact', project, (source or '').strip()),
        )
        if cursor.rowcount:
            return {'node_id': cursor.lastrowid, 'changed': True}
        existing = db.execute('SELECT id FROM nodes WHERE project = ? AND content = ?',
                              (project, content)).fetchone()
        return {'node_id': existing['id'], 'changed': False}

    current = _node(db, node_id, old_text)
    node_id = current['id']
    if action == 'remove':
        db.execute('DELETE FROM nodes WHERE id = ?', (node_id,))
        return {'node_id': node_id, 'changed': True}

    values = (
        _text(content),
        _text(category) if category is not None else current['category'],
        project.strip() if project is not None else current['project'],
        source.strip() if source is not None else current['source'],
    )
    changed = values != tuple(current[field] for field in ('content', 'category', 'project', 'source'))
    if changed:
        try:
            db.execute('UPDATE nodes SET content = ?, category = ?, project = ?, source = ? WHERE id = ?',
                       (*values, node_id))
        except sqlite3.IntegrityError as exc:
            raise ValueError('A knowledge node with that text already exists in this project.') from exc
    return {'node_id': node_id, 'changed': changed}


def _write_edge(db, action, *, node_id, related_id, relation):
    if node_id == related_id:
        raise ValueError('A knowledge relation must connect two different nodes.')
    _node(db, node_id)
    _node(db, related_id)
    args = (node_id, related_id, _text(relation))
    if action == 'link':
        cursor = db.execute(
            """INSERT INTO edges(source_id, target_id, relation) VALUES (?, ?, ?)
               ON CONFLICT(source_id, target_id, relation) DO NOTHING""", args)
    else:
        cursor = db.execute('DELETE FROM edges WHERE source_id = ? AND target_id = ? AND relation = ?', args)
    return {'changed': bool(cursor.rowcount)}


def maintain_knowledge(directory, action, **args):
    with closing(_connect(directory)) as db, db:
        if action in ('list', 'search'):
            result = _browse(db, **args)
            if action == 'list':
                result['markdown'] = ''.join(f"- {row['preview']}\n" for row in result['entries'])
        elif action == 'get':
            offset = args.pop('offset', 0)
            node = dict(_node(db, **args))
            end = offset + MAX_CONTENT
            next_offset = end if end < len(node['content']) else None
            node['content'] = node['content'][offset:end]
            result = {'node': node, 'next_offset': next_offset}
        elif action == 'neighbors':
            result = _neighbors(db, **args)
        elif action in ('add', 'replace', 'remove', 'link', 'unlink'):
            db.execute('BEGIN IMMEDIATE')
            handler = _write_edge if action in ('link', 'unlink') else _write_node
            result = handler(db, action, **args)
        else:
            raise ValueError(f'Unknown knowledge action: {action}')
        return {'target': 'knowledge', 'action': action, **result}
