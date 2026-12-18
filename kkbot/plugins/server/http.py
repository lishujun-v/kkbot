"""Local same-origin HTTP server and streaming agent API."""
import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from ...resources import WEBUI as ASSETS
from ..agent.service import Config, run_agent
from ..model.providers import create_model
from ..sessions.commands import reject_chat_command
from ..settings.store import SettingsStore
from ..settings.paths import AppPaths, initialize

LOGO_URL = '/assets/kkbot-logo'
DEFAULT_LOGO = 'kkbot-logo.png'
LOGO_TYPES = {'.svg': 'image/svg+xml', '.png': 'image/png'}
LOGO_HEADERS = {
    'Cache-Control': 'no-store',
    'Content-Security-Policy': "sandbox; default-src 'none'",
    'X-Content-Type-Options': 'nosniff',
}
FILES = {'/': ('index.html', 'text/html'), '/ui.css': ('ui.css', 'text/css'), '/theme.css': ('theme.css', 'text/css'),
         '/sidebar.css': ('sidebar.css', 'text/css'),
         '/discussion.css': ('discussion.css', 'text/css'),
         '/plugins/kkapps/style.css': ('plugins/kkapps/style.css', 'text/css'),
         '/plugins/creation/style.css': ('plugins/creation/style.css', 'text/css'),
         '/plugins/materials/style.css': ('plugins/materials/style.css', 'text/css'),
         '/plugins/settings/models/style.css': ('plugins/settings/models/style.css', 'text/css'),
         '/plugins/settings/devices/style.css': ('plugins/settings/devices/style.css', 'text/css'),
         '/appearance.css': ('appearance.css', 'text/css'),
         '/workbench.css': ('workbench.css', 'text/css'),
         '/plugins/task-board/board.html': ('plugins/task-board/board.html', 'text/html'),
         '/vendor/xterm/xterm.css': ('vendor/xterm/xterm.css', 'text/css'),
         '/vendor/xterm/xterm.mjs': ('vendor/xterm/xterm.mjs', 'text/javascript'),
         '/vendor/xterm/addon-fit.mjs': ('vendor/xterm/addon-fit.mjs', 'text/javascript'),
         '/conversation.css': ('conversation.css', 'text/css'),
         '/assets/workspace.svg': ('assets/workspace.svg', 'image/svg+xml'),
         '/assets/icons.svg': ('assets/icons.svg', 'image/svg+xml'),
         '/assets/kkbot-mark.png': ('assets/kkbot-mark.png', 'image/png'),
         '/composition.js': ('composition.js', 'text/javascript'),
         '/main.js': ('main.js', 'text/javascript'), '/transport.js': ('transport.js', 'text/javascript')}


def resolve_logo(name=None, user_directory=None):
    name = DEFAULT_LOGO if name is None else name
    relative = Path(name)
    mime = LOGO_TYPES.get(relative.suffix.lower())
    if relative.name != name or not mime or '\\' in name or '\0' in name:
        raise ValueError('server.logo 必须是 .svg 或 .png 文件名')
    directories = [ASSETS / 'assets']
    if user_directory is not None and not user_directory.is_symlink():
        directories.insert(0, user_directory)
    for directory in directories:
        candidate = directory / name
        if not candidate.is_symlink() and candidate.is_file():
            return candidate, mime
    raise ValueError(f'server.logo 找不到图片：{name}')


def asset_file(path, *, logo=None):
    """Resolve shipped WebUI files without exposing other project files."""
    if path == LOGO_URL:
        return logo if logo is not None else resolve_logo()
    if path in FILES:
        filename, mime = FILES[path]
        return ASSETS / filename, mime
    if not path.startswith(('/core/', '/plugins/')) or not path.endswith('.js'):
        return None
    candidate = (ASSETS / path.lstrip('/')).resolve()
    if not candidate.is_relative_to(ASSETS.resolve()) or not candidate.is_file():
        return None
    return candidate, 'text/javascript'
STORE = SettingsStore(AppPaths.default().settings)


class Handler(BaseHTTPRequestHandler):
    store = STORE
    model_factory = staticmethod(create_model)
    agent_run = staticmethod(run_agent)
    paths = None

    def allowed(self):
        port = self.server.server_port
        host = self.headers.get('Host')
        return host in {f'localhost:{port}', f'127.0.0.1:{port}'} and self.headers.get('Origin') in (None, 'http://' + host)

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed(): return self.send_error(403)
        path = urlsplit(self.path).path
        asset = asset_file(path)
        if asset is None: return self.send_error(404)
        filename, mime = asset
        data = filename.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mime + '; charset=utf-8' if mime.startswith('text/') else mime)
        if path == LOGO_URL:
            for name, value in LOGO_HEADERS.items():
                self.send_header(name, value)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self.allowed(): return self.send_error(403)
        if self.path != '/api/run': return self.send_error(404)
        if self.headers.get_content_type() != 'application/json': return self.send_error(415)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 524288: raise ValueError('请求大小无效')
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict): raise ValueError('请求格式无效')
            prompt, history = payload.get('prompt'), payload.get('history', [])
            if not isinstance(prompt, str) or not prompt.strip() or not isinstance(history, list) or len(history) > 24:
                raise ValueError('消息格式无效')
            reject_chat_command(prompt)
            for message in history:
                if (not isinstance(message, dict) or set(message) != {'role', 'content'}
                        or message['role'] not in ('user', 'assistant') or not isinstance(message['content'], str)):
                    raise ValueError('历史消息格式无效')
            settings = self.store.load()
            if not settings.get('api_key') or not settings.get('model'):
                raise ValueError('请先在设置中配置模型和 API Key')
            model = self.model_factory(settings)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return self.send_json(400, {'error': str(exc)})
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

        def emit(event):
            self.wfile.write(json.dumps(event, ensure_ascii=False).encode() + b'\n')
            self.wfile.flush()

        try:
            paths = self.paths or AppPaths.default()
            result = asyncio.run(self.agent_run(prompt, model, Config(data_dir=paths.data, workdir=paths.workspace, web_shell=True), observe=emit, history=history))
            if result['status'] == 'completed':
                emit({'type': 'response', 'content': result['final_answer']})
            elif result.get('stop_reason') in ('iteration_limit', 'repeated_tool_batch') and result.get('final_answer'):
                emit({'type': 'response', 'content': result['final_answer'], 'stop_reason': result['stop_reason']})
            else:
                emit({'type': 'error', 'message': result.get('stop_reason', '任务未完成')})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            try: emit({'type': 'error', 'message': '任务执行失败，请查看服务端日志'})
            except (BrokenPipeError, ConnectionResetError): pass
            import traceback
            traceback.print_exc()


async def serve(port=8765, *, store=None, model_factory=None, agent_run=None, inspection=None, session_factory=None, discussions=None, logo=None,
                configure=None, on_ready=None):
    paths = initialize()
    from .websocket import serve as serve_web
    await serve_web(port=port, store=store if store is not None else STORE,
                    model_factory=model_factory or create_model, agent_run=agent_run or run_agent,
                    paths=paths, inspection=inspection, session_factory=session_factory,
                    discussions=discussions, logo=logo, configure=configure, on_ready=on_ready)
