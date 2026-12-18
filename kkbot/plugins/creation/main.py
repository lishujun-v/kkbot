"""Local creative projects and their context for the main chat pipeline."""
import asyncio
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from aiohttp import web

from ..base import BuiltinPlugin

CREATION = 'web.creation'
SESSION_PREFIX = 'creation-'
PROJECT_ID = re.compile(r'[a-f0-9]{32}')
COLORS = ('#22252c', '#354fc2', '#b13154', '#197356')
MAX_POINTS = 20000
MAX_NOTE_CHARS = 16000
TEMPLATES = {
    'music': {'label': '音乐', 'summary': '从一句歌词或一个节奏开始', 'icon': 'music',
              'sections': ['灵感与主题', '歌词与旋律', '编曲与制作'],
              'prompts': ['帮我发散三个创作方向', '根据我的笔记拟一份编曲方案']},
    'image': {'label': '图片', 'summary': '记录构图、配色和视觉灵感', 'icon': 'image',
              'sections': ['画面构想', '构图与风格', '制作备注'],
              'prompts': ['结合草图给我三个构图方案', '把当前构想整理成图像生成提示词']},
    'patent': {'label': '专利', 'summary': '梳理技术问题、方案和附图', 'icon': 'file',
               'sections': ['背景与技术问题', '技术方案与创新点', '实施方式与附图'],
               'prompts': ['帮我梳理方案的创新点', '根据现有材料起草技术交底书']},
    'blank': {'label': '自由创作', 'summary': '留一页给还没定型的想法', 'icon': 'edit',
              'sections': ['创作笔记'], 'prompts': ['帮我发散三个创作方向', '把现有想法整理成初稿']},
}


class Conflict(Exception):
    pass


def validate_content(payload, sections):
    if not isinstance(payload, dict) or set(payload) != {'title', 'notes', 'strokes', 'revision'}:
        raise ValueError('项目内容格式有误')
    title, notes, strokes, revision = (payload[key] for key in ('title', 'notes', 'strokes', 'revision'))
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100:
        raise ValueError('名称需包含 1–100 个字符')
    if (not isinstance(notes, list) or len(notes) != sections or
            any(not isinstance(note, str) or len(note) > MAX_NOTE_CHARS for note in notes)):
        raise ValueError('每节笔记最多 16,000 个字符')
    if not isinstance(strokes, list) or len(strokes) > 1000 or type(revision) is not int:
        raise ValueError('项目版本或画板内容无效')
    total = 0
    for stroke in strokes:
        if not isinstance(stroke, dict) or set(stroke) != {'color', 'width', 'points'}:
            raise ValueError('画板笔迹有误')
        points = stroke['points']
        if (stroke['color'] not in COLORS or type(stroke['width']) is not int or
                not 1 <= stroke['width'] <= 12 or not isinstance(points, list) or not points):
            raise ValueError('画板笔迹有误')
        total += len(points)
        if total > MAX_POINTS or any(
            not isinstance(point, list) or len(point) != 2 or
            any(type(coord) is not int or not 0 <= coord <= limit for coord, limit in zip(point, (1000, 625)))
            for point in points
        ):
            raise ValueError('画板坐标有误或超出笔迹上限')
    title.encode()
    for note in notes:
        note.encode()
    return title.strip(), notes, strokes, revision


class Creation:
    def __init__(self, root, workspace):
        self.root = root
        self.workspace = workspace

    def connect(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(self.root / 'projects.sqlite3')
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        with closing(self.connect()) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY, template TEXT NOT NULL, title TEXT NOT NULL,
                notes TEXT NOT NULL, strokes TEXT NOT NULL, revision INTEGER NOT NULL, updated TEXT NOT NULL
            )''')

            db.execute("""CREATE TABLE IF NOT EXISTS note_changes (
                project_id TEXT NOT NULL, revision INTEGER NOT NULL, updated TEXT NOT NULL,
                changes TEXT NOT NULL, PRIMARY KEY(project_id, revision)
            )""")

    def history(self, project_id):
        self.get(project_id)
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT revision, updated, changes FROM note_changes
                                 WHERE project_id=? ORDER BY revision DESC LIMIT 30""", (project_id,))
            return [{**row, 'changes': json.loads(row['changes'])} for row in rows]

    def list(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                'SELECT id, template, title, updated FROM projects ORDER BY updated DESC, id DESC')]

    def get(self, project_id):
        if not isinstance(project_id, str) or not PROJECT_ID.fullmatch(project_id):
            raise KeyError(project_id)
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone()
        if row is None:
            raise KeyError(project_id)
        return {**dict(row), 'notes': json.loads(row['notes']), 'strokes': json.loads(row['strokes']),
                'session_id': SESSION_PREFIX + project_id}

    def create(self, payload):
        if not isinstance(payload, dict) or set(payload) != {'template', 'title'}:
            raise ValueError('项目参数有误')
        template = payload['template']
        if not isinstance(template, str) or template not in TEMPLATES:
            raise ValueError('请选择项目模板')
        title, notes, _, _ = validate_content(
            {'title': payload['title'], 'notes': [''] * len(TEMPLATES[template]['sections']),
             'revision': 0, 'strokes': []}, len(TEMPLATES[template]['sections']))
        project_id = uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO projects VALUES (?, ?, ?, ?, ?, 1, ?)',
                       (project_id, template, title, json.dumps(notes), '[]', datetime.now(timezone.utc).isoformat()))
        return self.get(project_id)

    def save(self, project_id, payload):
        project = self.get(project_id)
        title, notes, strokes, revision = validate_content(payload, len(project['notes']))
        if type(revision) is not int or revision != project['revision']:
            raise Conflict('项目已在其他窗口修改。请先复制当前改动，再重新打开项目。')
        updated = datetime.now(timezone.utc).isoformat()
        changes = [{'section': i, 'before': old, 'after': new}
                   for i, (old, new) in enumerate(zip(project['notes'], notes)) if old != new]
        with closing(self.connect()) as db, db:
            result = db.execute('UPDATE projects SET title=?, notes=?, strokes=?, revision=revision+1, updated=? '
                                'WHERE id=? AND revision=?',
                                (title, json.dumps(notes, ensure_ascii=False), json.dumps(strokes, separators=(',', ':')),
                                 updated, project_id, revision))
            if not result.rowcount:
                raise Conflict('项目已在其他窗口修改。请先复制当前改动，再重新打开项目。')
            if changes:
                db.execute('INSERT INTO note_changes VALUES (?, ?, ?, ?)',
                           (project_id, revision + 1, updated, json.dumps(changes, ensure_ascii=False)))
                db.execute('DELETE FROM note_changes WHERE project_id=? AND revision NOT IN '
                           '(SELECT revision FROM note_changes WHERE project_id=? ORDER BY revision DESC LIMIT 30)',
                           (project_id, project_id))
        return {'revision': revision + 1}

    def context(self, payload, session_id):
        if not isinstance(payload, dict) or session_id != SESSION_PREFIX + str(payload.get('id')):
            raise ValueError('会话与创作项目不匹配')
        return self.page_context(payload)

    def page_context(self, payload):
        if not isinstance(payload, dict) or set(payload) != {'id', 'revision', 'sketch'}:
            raise ValueError('创作项目参数有误')
        try:
            project = self.get(payload['id'])
        except KeyError as error:
            raise ValueError('创作项目不存在') from error
        if type(payload['revision']) is not int or payload['revision'] != project['revision']:
            raise ValueError('项目已更新，请重新打开后再发送')
        template = TEMPLATES[project['template']]
        background = {'修订号': project['revision'], '项目': project['title'], '模板': template['label'],
                      '笔记': dict(zip(template['sections'], project['notes']))}
        attachment = payload['sketch']
        if project['strokes']:
            if not isinstance(attachment, str):
                raise ValueError('请附上当前草图')
            path = Path(attachment).resolve()
            root = (self.workspace / 'uploads').resolve()
            if (path.name != 'creation-sketch.png' or path.parent.parent != root or
                    not PROJECT_ID.fullmatch(path.parent.name) or not path.is_file()):
                raise ValueError('草图附件不可用')
            background['画板'] = {'笔划数': len(project['strokes']), '宽度': 1000, '高度': 625,
                                 '笔划坐标示例': [stroke['points'][::max(1, (len(stroke['points']) + 7) // 8)]
                                                  for stroke in project['strokes'][:24]]}
        elif attachment is not None:
            raise ValueError('当前项目没有草图')
        directory = self.workspace / 'creation' / project['id']
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if attachment is not None:
            snapshot = directory / f".kkbot-sketch-{project['revision']}.json"
            with NamedTemporaryFile(dir=directory, delete=False, mode='w', encoding='utf-8') as temp:
                try:
                    json.dump({'width': 1000, 'height': 625, 'strokes': project['strokes']}, temp,
                              separators=(',', ':'))
                    temp.close()
                    Path(temp.name).replace(snapshot)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
            background['画板']['完整笔迹文件'] = snapshot.name
        guidance = Path(__file__).with_name('guidance.md').read_text(encoding='utf-8')
        text = guidance + json.dumps(background, ensure_ascii=False, separators=(',', ':'))
        if attachment is not None:
            text += '\n\n附件文件路径：\n- ' + str(path)
        return text, directory

    async def handle(self, request):
        project_id = request.match_info.get('project_id')
        headers = {'Cache-Control': 'no-store'}
        try:
            if request.method == 'GET':
                if project_id:
                    reader = self.history if request.query.get('history') == 'notes' else self.get
                    data = await asyncio.to_thread(reader, project_id)
                else:
                    data = {'templates': TEMPLATES, 'projects': await asyncio.to_thread(self.list),
                            'colors': COLORS}
                return web.json_response(data, headers=headers)
            if request.content_type != 'application/json':
                raise web.HTTPUnsupportedMediaType()
            body = bytearray()
            async for chunk in request.content.iter_chunked(64 * 1024):
                body.extend(chunk)
                if len(body) > 700_000:
                    raise web.HTTPRequestEntityTooLarge(max_size=700_000, actual_size=len(body))
            payload = json.loads(body.decode())
            if request.method == 'POST':
                return web.json_response(await asyncio.to_thread(self.create, payload), status=201, headers=headers)
            return web.json_response(await asyncio.to_thread(self.save, project_id, payload), headers=headers)
        except KeyError:
            return web.json_response({'error': '创作项目不存在'}, status=404, headers=headers)
        except Conflict as error:
            return web.json_response({'error': str(error)}, status=409, headers=headers)
        except (ValueError, RecursionError) as error:
            return web.json_response({'error': str(error)}, status=400, headers=headers)


class CreationPlugin(BuiltinPlugin):
    name = 'creation'
    provides = (CREATION,)
    web_routes = (
        ('GET', '/api/creation', CREATION, 'handle'),
        ('POST', '/api/creation', CREATION, 'handle'),
        ('GET', '/api/creation/{project_id}', CREATION, 'handle'),
        ('PUT', '/api/creation/{project_id}', CREATION, 'handle'),
    )

    def __init__(self, config, *, data_dir, workspace):
        super().__init__(config)
        self.service = Creation(data_dir / 'creation', workspace)

    async def setup(self, ctx):
        await asyncio.to_thread(self.service.initialize)
        ctx.provide(CREATION, self.service)
