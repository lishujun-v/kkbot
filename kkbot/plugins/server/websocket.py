"""Same-origin HTTP and WebSocket transport for the local server plugin."""
import asyncio
import json
from pathlib import Path

from ..notifications import NOTIFICATIONS
from ..observability.logging import get_logger
from ...cordis import Runtime
from ..artifacts.http import serve_file
from ..kkapps import APP_CATALOG, APP_STORAGE
from ..creation import SESSION_PREFIX
from ..sessions.visibility import RETIRED_PREFIXES
from ..kkapps.preview import PREVIEW
from ..kkapps.http import ASSET_ROUTE, STORAGE_ROUTE, register_routes as register_kkapps_routes
from ..messaging.outbox import Outbox
from ..messaging.message_processor import execute_agent
from ..model import REASONING_EFFORTS, reasoning_options
from ..agent.task_modes import DEFAULT_TASK_MODE

from aiohttp import WSMsgType, web

from .http import LOGO_HEADERS, LOGO_URL, asset_file, resolve_logo
from .composition import SERVER_PLUGINS, register_feature_routes
from .directories import create_directory, list_directories
from .uploads import save_attachment
from ..sessions.session import SessionStore, with_file_references
from ..messaging.run_access import RUN_ACCESS, validate_run

log = get_logger(__name__)
MAX_MESSAGE = 524288


def create_app(*, store, model_factory, agent_run, paths, inspection=None, session_factory=None, discussions=None, logo=None):
    root = getattr(paths, 'root', None)
    apps_directory = getattr(paths, 'apps', (root if root is not None else paths.data) / 'apps')
    brand_logo = resolve_logo(logo, root / 'branding' if root is not None else None)

    @web.middleware
    async def local_only(request, handler):
        host = request.headers.get('Host', '')
        port = request.transport.get_extra_info('sockname')[1]
        origin = request.headers.get('Origin')
        sandbox_route = request.match_info.route.name in (ASSET_ROUTE, STORAGE_ROUTE)
        if (host not in {f'localhost:{port}', f'127.0.0.1:{port}'}
                or (origin not in (None, 'http://' + host) and not (sandbox_route and origin == 'null'))):
            raise web.HTTPForbidden()
        return await handler(request)

    # A 20 MiB image expands to nearly 27 MiB when encoded as a data URL.
    app = web.Application(middlewares=[local_only], client_max_size=29 * 1024 * 1024)
    sessions = (session_factory or SessionStore)(paths.workspace)
    session_lanes = {}
    app_scope = Runtime()
    scheduler = None
    artifacts = None
    sockets = set()
    detach_scope = None

    async def execute(prompt, history, model, workdir, emit, run_id=None, *, execution_mode='safe', approval=None, agent_mode='react', ask_user=None, resume_plan=None, controls=None, task_mode=DEFAULT_TASK_MODE, resume_workflow=None, browser_preview=None, checkpoint=None, capture_changes=False):
        app_publish_directory = None if checkpoint is not None and task_mode == 'code' else apps_directory

        async def run(publish):
            return await execute_agent(agent_run, paths, inspection, prompt, history, model, workdir,
                                       publish, run_id, scheduler=scheduler if checkpoint is None else None,
                                       execution_mode=execution_mode, approval=approval, agent_mode=agent_mode, ask_user=ask_user, resume_plan=resume_plan,
                                       controls=controls, task_mode=task_mode, resume_workflow=resume_workflow,
                                       apps_directory=app_publish_directory, browser_preview=browser_preview,
                                       checkpoint=checkpoint)

        if artifacts is None:
            return await run(emit)
        terminal_event = None

        def publish(event):
            nonlocal terminal_event
            if event.get('type') in ('response', 'error'):
                terminal_event = event
            else:
                emit(event)

        async with artifacts.track(workdir, emit, include_diffs=capture_changes or task_mode == 'code'):
            await run(publish)
        if terminal_event is not None:
            emit(terminal_event)

    async def start_services(_app):
        nonlocal scheduler, artifacts, detach_scope
        arguments = dict(discussion_updates=discussion_updates, workspace=paths.workspace, apps=apps_directory, sessions=sessions, execute=execute,
                         model_factory=model_factory, settings=store, lanes=session_lanes,
                         resolve_workspace=resolve_workspace, routed=True, data_dir=paths.data)
        for plugin, keys in SERVER_PLUGINS.items():
            await app_scope.mount(plugin({}, **{key: arguments[key] for key in keys}))
        app_scope.ensure_ready()
        artifacts = app_scope.get_service('workspace.artifacts')
        scheduler = app_scope.get_service('task.scheduler')
        if inspection:
            detach_scope = inspection['attach']('Web Server', app_scope, 'server')

    async def close_services(_app):
        try:
            await app_scope.close()
        finally:
            if detach_scope:
                detach_scope()

    async def close_terminals(_app):
        await app_scope.get_service('web.workbench').terminals.close()

    async def close_sockets(_app):
        await asyncio.gather(*(ws.close(code=1001) for ws in tuple(sockets)))

    app.on_startup.append(start_services)
    app.on_shutdown.append(close_sockets)
    app.on_shutdown.append(close_terminals)
    app.on_cleanup.append(close_services)

    async def close_sessions(_app):
        sessions.close()
    app.on_cleanup.append(close_sessions)

    async def session_list(request):
        if request.method == 'POST':
            try:
                return web.json_response(sessions.create_session((await request.json()).get('project_id')), status=201)
            except KeyError:
                return web.json_response({'error': '项目不存在'}, status=404)
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                return web.json_response({'error': str(exc)}, status=400)
        live_sessions = set(app_scope.get_service('message.processor').session_ids.values())
        rows = [row for row in sessions.list(request.query.get('q', ''))
                if not row['id'].startswith((SESSION_PREFIX, *RETIRED_PREFIXES))]
        return web.json_response({'sessions': [{**row, 'live': row['id'] in live_sessions} for row in rows]},
                                 headers={'Cache-Control': 'no-store'})

    async def projects(request):
        if request.method == 'GET':
            return web.json_response({'projects': sessions.projects()})
        try:
            data = await request.json()
            path = data.get('path')
            if isinstance(path, str):
                candidate = Path(path).expanduser().resolve()
                root = paths.root.resolve()
                allowed_workspace = candidate.is_relative_to(paths.workspace.resolve()) and not candidate.is_relative_to(paths.workspace.resolve() / 'sessions')
                if candidate == Path(candidate.anchor) or root.is_relative_to(candidate) or (candidate.is_relative_to(root) and not allowed_workspace):
                    raise ValueError('请选择不包含 kkbot 数据目录的项目目录')
            return web.json_response(sessions.add_project(path), status=201)
        except (ValueError, TypeError, OSError, RuntimeError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def browse_directories(request):
        try:
            result = await asyncio.to_thread(list_directories, request.query.get('path') or None, request.query.get('show_hidden') == 'true')
            return web.json_response(result)
        except (ValueError, OSError, RuntimeError) as exc:
            return web.json_response({'error': f'无法打开目录：{exc}'}, status=400)

    async def make_directory(request):
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError('请求格式无效')
            result = await asyncio.to_thread(create_directory, data.get('path'), data.get('name'))
            return web.json_response(result, status=201)
        except (ValueError, TypeError, OSError, RuntimeError, json.JSONDecodeError) as exc:
            return web.json_response({'error': f'无法创建文件夹：{exc}'}, status=400)

    async def project_delete(request):
        project_id = request.match_info['project_id']
        if any(row['project_id'] == project_id and row['id'] in session_lanes for row in sessions.list()):
            return web.json_response({'error': '项目有运行中的任务，无法移除'}, status=409)
        try:
            sessions.remove_project(project_id)
            return web.json_response({'ok': True})
        except KeyError:
            return web.json_response({'error': '项目不存在'}, status=404)

    async def session_detail(request):
        session_id = request.match_info['session_id']
        try:
            if request.method == 'GET':
                processor = app_scope.get_service('message.processor')
                live = dict(processor.session_ids)
                compact = getattr(request, 'query', {}).get('view') == 'chat'
                session = await sessions.display(session_id) if compact else sessions.get(session_id)
                for run in session['runs']:
                    if live.get(run['id']) == session_id:
                        run['live'] = True
                return web.json_response(session, headers={'Cache-Control': 'no-store'},
                                         dumps=lambda value: json.dumps(value, ensure_ascii=False))
            if session_id in session_lanes:
                return web.json_response({'error': '任务运行期间不能修改会话'}, status=409)
            if request.method == 'DELETE':
                sessions.delete(session_id)
                app_scope.get_service(NOTIFICATIONS).remove_session(session_id)
            else:
                sessions.rename(session_id, (await request.json()).get('title'))
            return web.json_response({'ok': True})
        except KeyError:
            return web.json_response({'error': '会话不存在'}, status=404)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def profiles(request):
        if request.method == 'GET':
            data = store.profiles()
            for profile in data['profiles']:
                profile['reasoning'] = reasoning_options(profile)
            return web.json_response({**data, 'reasoning_efforts': REASONING_EFFORTS})
        try:
            return web.json_response(store.save_profile(await request.json()))
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def providers(request):
        try:
            if request.method == 'GET':
                return web.json_response(store.providers())
            if request.method == 'DELETE':
                return web.json_response(store.delete_provider(request.match_info['provider_id']))
            return web.json_response(store.save_provider(await request.json()))
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def profile_action(request):
        try:
            profile_id = request.match_info['profile_id']
            if request.method == 'DELETE':
                return web.json_response(store.change_profiles(profile_id, delete=True))
            if request.match_info['action'] == 'default':
                return web.json_response(store.change_profiles(profile_id))
            model = model_factory(store.select(profile_id))
            await asyncio.wait_for(model.complete([{'role': 'user', 'content': 'Reply OK.'}], []), timeout=30)
            return web.json_response({'ok': True})
        except (ValueError, TypeError, KeyError) as exc:
            return web.json_response({'error': str(exc)}, status=400)
        except Exception:
            log.exception('Model connection test failed')
            return web.json_response({'error': '连接测试失败，请检查配置和服务端日志'}, status=502)

    async def ui_preferences(request):
        if request.method == 'GET':
            return web.json_response(store.ui_preferences())
        try:
            return web.json_response(store.save_ui_preferences(await request.json()))
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def workspace(request):
        root = paths.workspace.resolve()
        directories = sorted(str(p) for p in root.iterdir()
                             if p.is_dir() and p.name != 'sessions' and p.resolve().is_relative_to(root))
        return web.json_response({'workspace': str(root), 'directories': directories})

    def resolve_workspace(value):
        root = paths.workspace.resolve()
        if value is None or value == '':
            return root
        if not isinstance(value, str) or len(value) > 4096:
            raise ValueError('工作路径无效')
        try:
            selected = Path(value).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            raise ValueError('工作路径不存在') from None
        permitted = selected.is_relative_to(root) or any(selected.is_relative_to(Path(p['path'])) for p in sessions.projects())
        if not selected.is_dir() or not permitted or selected.is_relative_to(root / 'sessions'):
            raise ValueError('工作路径必须位于 workspace 或已添加的项目内，且不能是 sessions 目录')
        return selected

    async def workspace_file(request):
        return await serve_file(request, artifacts, sessions, resolve_workspace)

    async def asset(request):
        asset = asset_file(request.path, logo=brand_logo)
        if asset is None:
            raise web.HTTPNotFound()
        filename, mime = asset
        charset = 'utf-8' if mime.startswith('text/') else None
        headers = LOGO_HEADERS if request.path == LOGO_URL else None
        return web.Response(body=filename.read_bytes(), content_type=mime, charset=charset, headers=headers)

    async def socket(request):
        ws = web.WebSocketResponse(max_msg_size=MAX_MESSAGE, heartbeat=30)
        await ws.prepare(request)
        sockets.add(ws)
        log.info('WebSocket connected')
        outbox = Outbox()
        origin = getattr(request, 'headers', {}).get('Origin')
        connection = app_scope.get_service(RUN_ACCESS).connect(
            outbox.publish, allow_context=bool(origin and origin == f'{request.scheme}://{request.host}'),
            preview=app_scope.get_service(PREVIEW))

        async def send_events():
            while True:
                event = await outbox.receive()
                try:
                    await ws.send_json(event)
                except (ConnectionError, RuntimeError):
                    log.exception('WebSocket event delivery failed')
                    await ws.close()
                    return

        sender = asyncio.create_task(send_events())
        try:
            async for message in ws:
                if message.type != WSMsgType.TEXT:
                    if message.type == WSMsgType.ERROR:
                        break
                    continue
                data = None
                try:
                    data = json.loads(message.data)
                    await connection.dispatch(data)
                except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                    outbox.publish({'type': 'error', 'message': str(exc), 'run_id': data.get('run_id') if isinstance(data, dict) else None})
        finally:
            log.info('WebSocket disconnected')
            sockets.discard(ws)
            connection.close()
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        return ws

    async def stream(request):
        try:
            payload = await request.json()
            if not isinstance(payload, dict) or payload.get('execution_mode', 'safe') != 'safe':
                raise ValueError('该接口只支持安全模式；请使用 WebSocket')
            run = app_scope.get_service(RUN_ACCESS).prepare(payload)
            prompt = with_file_references(run.prompt, run.references)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)
        response = web.StreamResponse(headers={'Content-Type': 'application/x-ndjson; charset=utf-8', 'Cache-Control': 'no-store'})
        await response.prepare(request)
        queue = asyncio.Queue()
        task = asyncio.create_task(execute(prompt, run.history, run.model, run.workdir, queue.put_nowait,
                                           agent_mode=payload.get('agent_mode', 'react'),
                                           task_mode=payload.get('task_mode', DEFAULT_TASK_MODE)))
        getter = None
        try:
            while True:
                if task.done() and queue.empty():
                    break
                getter = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
                if getter in done:
                    await response.write(json.dumps(getter.result(), ensure_ascii=False).encode() + b'\n')
                else:
                    getter.cancel()
                    await asyncio.gather(getter, return_exceptions=True)
        except (ConnectionError, asyncio.CancelledError):
            task.cancel()
            raise
        finally:
            if getter and not getter.done():
                getter.cancel()
                await asyncio.gather(getter, return_exceptions=True)
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return response

    register_feature_routes(app.router, app_scope, SERVER_PLUGINS)
    app.router.add_route('*', '/api/providers', providers)
    app.router.add_delete('/api/providers/{provider_id}', providers)
    app.router.add_route('*', '/api/ui-preferences', ui_preferences)
    app.router.add_route('*', '/api/profiles', profiles)
    app.router.add_delete('/api/profiles/{profile_id}', profile_action)
    app.router.add_post('/api/profiles/{profile_id}/{action:default|test}', profile_action)

    async def upload_attachment(request):
        return await save_attachment(request, paths.workspace)

    app.router.add_post('/api/attachments', upload_attachment)
    app.router.add_get('/api/workspace', workspace)
    app.router.add_get('/api/sessions', session_list)
    app.router.add_post('/api/sessions', session_list)
    async def session_command(request):
        return await app_scope.get_service('web.session-commands')(request)

    app.router.add_post('/api/session-commands/{command:clear|new|compact}', session_command)
    app.router.add_get('/api/directories', browse_directories)
    app.router.add_post('/api/directories', make_directory)
    app.router.add_get('/api/projects', projects)
    app.router.add_post('/api/projects', projects)
    app.router.add_delete('/api/projects/{project_id}', project_delete)
    app.router.add_route('GET', '/api/sessions/{session_id}', session_detail)
    app.router.add_route('PATCH', '/api/sessions/{session_id}', session_detail)
    app.router.add_route('DELETE', '/api/sessions/{session_id}', session_detail)
    app.router.add_get('/api/sessions/{session_id}/runs/{run_id}/file', workspace_file, allow_head=False)
    async def notifications(request):
        return await app_scope.get_service(NOTIFICATIONS).connect(request, sockets)

    app.router.add_get('/api/notifications', notifications)
    app.router.add_get('/api/ws', socket)
    app.router.add_post('/api/run', stream)
    discussion_updates = discussions(app, paths) if discussions else None
    register_kkapps_routes(app, lambda: app_scope.get_service(APP_CATALOG),
                          lambda: app_scope.get_service(APP_STORAGE))
    app.router.add_get('/{path:.*}', asset)
    return app


async def serve(*, port, store, model_factory, agent_run, paths, inspection=None, session_factory=None, discussions=None, logo=None,
                configure=None, on_ready=None):
    app = create_app(store=store, model_factory=model_factory, agent_run=agent_run, paths=paths, inspection=inspection,
                     session_factory=session_factory, discussions=discussions, logo=logo)
    if configure:
        configure(app)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, host='127.0.0.1', port=port).start()
        url = f'http://127.0.0.1:{runner.addresses[0][1]}'
        print(f'kkbot: {url}', flush=True)
        if on_ready:
            await on_ready(url)
        else:
            await asyncio.Event().wait()
    finally:
        await runner.cleanup()
