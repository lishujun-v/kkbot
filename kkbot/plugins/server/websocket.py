"""Same-origin HTTP and WebSocket transport for the local server plugin."""
import asyncio
import json
import os
from pathlib import Path
from functools import partial

from ..notifications import NOTIFICATIONS
from ..observability.logging import get_logger
from ...cordis import Runtime
from ..artifacts.http import serve_file
from ..kkapps import APP_CATALOG, APP_STORAGE
from ..creation import CREATION
from ..materials import MATERIALS
from ..creation.main import SESSION_PREFIX
from ..evolution import EVOLUTION, SESSION_PREFIX as EVOLUTION_SESSION_PREFIX
from ..evolution.http import register_routes as register_evolution_routes
from ..evolution.preview import PREVIEW_LABEL, PREVIEW_TOKEN
from ..kkapps.preview import PREVIEW
from ..kkapps.http import ASSET_ROUTE, STORAGE_ROUTE, register_routes as register_kkapps_routes
from ..messaging.outbox import Outbox
from ..messaging.message_processor import TERMINAL_EVENTS, execute_agent, visible_event
from ..model import REASONING_EFFORTS, apply_reasoning_effort, reasoning_options, resolve_reasoning_effort
from ..model.auxiliary import AUXILIARY_MODELS
from ..agent.task_modes import DEFAULT_TASK_MODE, validate_task_mode

from aiohttp import WSMsgType, web

from .http import LOGO_HEADERS, LOGO_URL, asset_file, resolve_logo
from .composition import SERVER_PLUGINS
from .directories import create_directory, list_directories
from .uploads import save_attachment
from ..sessions.session import SessionStore, validate_file_references, with_file_references
from ..sessions.commands import reject_chat_command

log = get_logger(__name__)
MAX_MESSAGE = 524288


def validate_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('请求格式无效')
    prompt, history = payload.get('prompt'), payload.get('history', [])
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(history, list) or len(history) > 24:
        raise ValueError('消息格式无效')
    reject_chat_command(prompt)
    for message in history:
        if (not isinstance(message, dict) or set(message) != {'role', 'content'}
                or message['role'] not in ('user', 'assistant') or not isinstance(message['content'], str)):
            raise ValueError('历史消息格式无效')
    return prompt, history


def create_app(*, store, model_factory, agent_run, paths, inspection=None, session_factory=None, plugin_manager=None, discussions=None, logo=None):
    root = getattr(paths, 'root', None)
    apps_directory = getattr(paths, 'apps', (root if root is not None else paths.data) / 'apps')
    brand_logo = resolve_logo(logo, root / 'branding' if root is not None else None)

    @web.middleware
    async def local_only(request, handler):
        # TODO: 公网部署时建议加认证机制
        # host = request.headers.get('Host', '')
        # port = request.transport.get_extra_info('sockname')[1]
        # origin = request.headers.get('Origin')
        # sandbox_route = request.match_info.route.name in (ASSET_ROUTE, STORAGE_ROUTE)
        # if (host not in {f'localhost:{port}', f'127.0.0.1:{port}'}
        #         or (origin not in (None, 'http://' + host) and not (sandbox_route and origin == 'null'))):
        #     raise web.HTTPForbidden()
        return await handler(request)

    # A 20 MiB image expands to nearly 27 MiB when encoded as a data URL.
    app = web.Application(middlewares=[local_only], client_max_size=29 * 1024 * 1024)
    sessions = (session_factory or SessionStore)(paths.workspace)
    session_lanes = {}
    app_scope = Runtime()
    scheduler = None
    evolution = None
    artifacts = None
    foreground_streams = set()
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
                                       evolution=evolution if evolution and not evolution.preview_instance else None,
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
        nonlocal scheduler, evolution, artifacts, detach_scope
        arguments = dict(discussion_updates=discussion_updates, workspace=paths.workspace, apps=apps_directory, sessions=sessions, execute=execute,
                         model_factory=model_factory, settings=store, lanes=session_lanes,
                         resolve_workspace=resolve_workspace, routed=True, data_dir=paths.data,
                         load_model=load_model, foreground=lambda: bool(foreground_streams))
        for plugin, keys in SERVER_PLUGINS.items():
            await app_scope.mount(plugin({}, **{key: arguments[key] for key in keys}))
        app_scope.ensure_ready()
        artifacts = app_scope.get_service('workspace.artifacts')
        scheduler = app_scope.get_service('task.scheduler')
        evolution = app_scope.get_service(EVOLUTION)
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
                if not row['id'].startswith((SESSION_PREFIX, EVOLUTION_SESSION_PREFIX))]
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

    async def plugins(request):
        if inspection is None:
            raise web.HTTPServiceUnavailable(text='插件观测服务不可用')
        return web.json_response(inspection['snapshot'](), headers={'Cache-Control': 'no-store'})

    async def plugin_management(request):
        if plugin_manager is None:
            raise web.HTTPServiceUnavailable(text='插件管理服务不可用')
        try:
            if request.method == 'GET':
                return web.json_response({'plugins': plugin_manager['list']()})
            value = await request.json()
            if not isinstance(value, dict) or set(value) != {'enabled'}:
                raise ValueError('插件状态无效')
            plugins = await plugin_manager['change'](request.match_info['name'], value['enabled'])
            app_scope.get_service(NOTIFICATIONS).record('plugins', 'plugins')
            return web.json_response({'plugins': plugins})
        except (ValueError, TypeError, KeyError, json.JSONDecodeError, RuntimeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def schedules(request):
        scheduler = app_scope.get_service('task.scheduler')
        if request.method == 'GET':
            return web.json_response({'schedules': scheduler.list()})
        try:
            return web.json_response(scheduler.create(await request.json()), status=201)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    async def delete_schedule(request):
        try:
            app_scope.get_service('task.scheduler').delete(request.match_info['schedule_id'])
            return web.json_response({'ok': True})
        except KeyError:
            return web.json_response({'error': '定时任务不存在'}, status=404)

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

    def load_model(model_id, effort):
        settings = store.select(model_id) if model_id is not None else store.load()
        if not settings.get('api_key') or not settings.get('model'):
            raise ValueError('请先在设置中配置模型和 API Key')
        effort = resolve_reasoning_effort(settings, effort)
        model = model_factory(apply_reasoning_effort(settings, effort))
        if hasattr(model, 'upload_root'):
            model.upload_root = paths.workspace / 'uploads'
        return model, settings.get('id', model_id), effort

    def prepare(payload):
        prompt, history = validate_run(payload)
        references = validate_file_references(payload.get('file_references', []))
        model, model_id, effort = load_model(payload.get('model_id'), payload.get('reasoning_effort'))
        if payload.get('execution_mode', 'safe') not in ('safe', 'ask', 'auto'):
            raise ValueError('执行模式无效')
        if payload.get('agent_mode', 'react') not in ('react', 'plan'):
            raise ValueError('Agent 模式无效')
        validate_task_mode(payload.get('task_mode', DEFAULT_TASK_MODE))
        return prompt, history, model, model_id, resolve_workspace(payload.get('workdir')), references, effort

    async def socket(request):
        ws = web.WebSocketResponse(max_msg_size=MAX_MESSAGE, heartbeat=30)
        await ws.prepare(request)
        sockets.add(ws)
        log.info('WebSocket connected')
        approval = app_scope.get_service('approval.broker')
        questions = app_scope.get_service('question.broker')
        preview = app_scope.get_service(PREVIEW)
        processor = app_scope.get_service('message.processor')
        bus = app_scope.get_service('message.outbox')
        outbox = Outbox()
        subscriptions = {}
        connection_lane = object()

        def subscribe(run_id, session_id):
            subscriptions[run_id] = session_id
            bus.subscribe(run_id, publish_run)
            preview.attach(run_id, connection_lane, outbox.publish)

        def unsubscribe(run_id):
            subscriptions.pop(run_id, None)
            bus.unsubscribe(run_id, publish_run)
            preview.detach(run_id, connection_lane)

        def publish_run(event):
            if event.get('type') in TERMINAL_EVENTS:
                unsubscribe(event['run_id'])
            outbox.publish(event)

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
                    if not isinstance(data, dict):
                        raise ValueError('不支持的消息类型')
                    run_id = data.get('run_id')
                    if not isinstance(run_id, str) or not 1 <= len(run_id) <= 128 or not all(c.isascii() and (c.isalnum() or c in '-_') for c in run_id):
                        raise ValueError('任务 ID 无效')
                    kind = data.get('type')
                    if kind == 'app_preview_result':
                        if run_id in subscriptions:
                            preview.resolve(connection_lane, run_id, data.get('request_id'), data.get('result'))
                        continue
                    if kind == 'update_run_settings':
                        request_id = data.get('request_id')
                        try:
                            if run_id not in subscriptions:
                                raise ValueError('当前连接未订阅此任务')
                            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
                                raise ValueError('设置请求 ID 无效')
                            changes = data.get('settings')
                            if not isinstance(changes, dict) or not changes or changes.keys() - {
                                    'model_id', 'reasoning_effort', 'execution_mode', 'task_mode'}:
                                raise ValueError('任务设置无效')
                            processor.update_settings(run_id, changes, load_model, request_id)
                        except (ValueError, TypeError, KeyError) as exc:
                            outbox.publish({'type': 'run_settings_error', 'run_id': run_id,
                                            'request_id': request_id, 'message': str(exc)})
                        continue
                    if kind in ('cancel', 'user_answer', 'approval_decision'):
                        if run_id not in subscriptions:
                            continue
                        request_id = data.get('request_id')
                        if kind == 'cancel':
                            processor.cancel(run_id)
                        elif kind == 'user_answer':
                            if not questions.answer(run_id, request_id, data.get('answer')):
                                outbox.publish({'type': 'user_answer_error', 'run_id': run_id, 'request_id': request_id, 'message': '回答无效或问题已失效'})
                        elif not isinstance(request_id, str) or not approval.decide(run_id, request_id, data.get('approved')):
                            outbox.publish({'type': 'approval_error', 'run_id': run_id, 'request_id': request_id, 'message': '授权请求无效或已失效'})
                        continue
                    if kind not in ('run', 'resume'):
                        raise ValueError('不支持的消息类型')
                    session_id = data.get('session_id')
                    if session_id is not None and (not isinstance(session_id, str) or not 1 <= len(session_id) <= 128):
                        raise ValueError('会话 ID 无效')
                    if kind == 'resume':
                        cursor = data.get('after', 0)
                        if not session_id or type(cursor) is not int or not 0 <= cursor < 2**63:
                            raise ValueError('恢复参数无效')
                        run_status = sessions.run_status(session_id, run_id)
                        # Replay and subscribe without yielding, so no live frame can fall between them.
                        for event in sessions.events_after(run_id, cursor):
                            envelope = visible_event(event, run_id, session_id)
                            if envelope is not None:
                                outbox.publish(envelope)
                        if processor.session_ids.get(run_id) == session_id:
                            subscribe(run_id, session_id)
                            outbox.publish({'type': 'attached', 'run_id': run_id, 'status': run_status})
                        elif run_status in ('queued', 'running', 'interrupted'):
                            outbox.publish({'type': 'interrupted', 'run_id': run_id})
                        continue
                    prompt, history, model, model_id, workdir, references, effort = prepare(data)
                    background = ''
                    if 'kkapps' in data:
                        raise ValueError('KKApps 应用对话已停用')
                    page_resource = None
                    workspace_chat = 'workspace_context' in data
                    page_chat = 'page_context' in data
                    if page_chat and (workspace_chat or 'creation' in data):
                        raise ValueError('不能同时指定多个页面背景')
                    if workspace_chat and 'creation' in data:
                        raise ValueError('不能同时指定工作空间和创作项目')
                    if 'creation' in data:
                        if request.headers.get('Origin') != f'{request.scheme}://{request.host}':
                            raise ValueError('创作对话需要同源宿主')
                        background, directory = await asyncio.to_thread(
                            app_scope.get_service(CREATION).context, data['creation'], session_id)
                        workdir = resolve_workspace(str(directory))
                    elif session_id and session_id.startswith(SESSION_PREFIX):
                        raise ValueError('请在创作中心打开项目后发送')
                    elif session_id and session_id.startswith(EVOLUTION_SESSION_PREFIX):
                        raise ValueError('请在自我进化页面管理此任务')
                    elif workspace_chat or page_chat:
                        if request.headers.get('Origin') != f'{request.scheme}://{request.host}':
                            raise ValueError('工作空间对话需要同源宿主')
                        selection = data['page_context' if page_chat else 'workspace_context']
                        if page_chat and isinstance(selection, dict) and 'resource' in selection:
                            if selection.get('page') != 'creation' or 'files' in selection:
                                raise ValueError('功能页项目背景无效')
                            background, directory = await asyncio.to_thread(
                                app_scope.get_service(CREATION).page_context, selection['resource'])
                            workdir = resolve_workspace(str(directory))
                            page_resource = {'page': 'creation', 'id': selection['resource']['id']}
                        else:
                            background = await asyncio.to_thread(
                                app_scope.get_service('web.workbench').context, workdir, selection, page=page_chat)
                    processor.submit(background=background, capture_changes=workspace_chat, page_resource=page_resource,
                                     run_id=run_id, session_id=session_id, prompt=prompt, history=history,
                                     model=model, workdir=workdir, model_id=model_id,
                                     execution_mode=data.get('execution_mode', 'safe'), agent_mode=data.get('agent_mode', 'react'),
                                     reasoning_effort=effort, connection_lane=connection_lane,
                                     task_mode=data.get('task_mode', DEFAULT_TASK_MODE),
                                     on_admitted=lambda: subscribe(run_id, session_id), file_references=references,
                                     live_settings=True, browser_preview=partial(preview.request, run_id))
                    log.info('WebSocket run accepted run_id={} history_messages={}', run_id, len(history))
                except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                    outbox.publish({'type': 'error', 'message': str(exc), 'run_id': data.get('run_id') if isinstance(data, dict) else None})
        finally:
            log.info('WebSocket disconnected')
            sockets.discard(ws)
            for run_id, session_id in tuple(subscriptions.items()):
                unsubscribe(run_id)
                if session_id is None:
                    processor.cancel(run_id)
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        return ws

    async def stream(request):
        try:
            payload = await request.json()
            if payload.get('execution_mode', 'safe') != 'safe':
                raise ValueError('该接口只支持安全模式；请使用 WebSocket')
            prompt, history, model, _, workdir, references = prepare(payload)
            prompt = with_file_references(prompt, references)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)
        response = web.StreamResponse(headers={'Content-Type': 'application/x-ndjson; charset=utf-8', 'Cache-Control': 'no-store'})
        await response.prepare(request)
        queue = asyncio.Queue()
        task = asyncio.create_task(execute(prompt, history, model, workdir, queue.put_nowait,
                                           agent_mode=payload.get('agent_mode', 'react'),
                                           task_mode=payload.get('task_mode', DEFAULT_TASK_MODE)))
        foreground_streams.add(task)
        task.add_done_callback(foreground_streams.discard)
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

    app.router.add_route('*', '/api/providers', providers)
    app.router.add_delete('/api/providers/{provider_id}', providers)
    app.router.add_route('*', '/api/ui-preferences', ui_preferences)
    app.router.add_route('*', '/api/profiles', profiles)
    app.router.add_delete('/api/profiles/{profile_id}', profile_action)
    app.router.add_post('/api/profiles/{profile_id}/{action:default|test}', profile_action)

    async def auxiliary_models(request):
        return await app_scope.get_service(AUXILIARY_MODELS).handle(request)

    app.router.add_get('/api/auxiliary-models', auxiliary_models)
    app.router.add_post('/api/auxiliary-models', auxiliary_models)
    app.router.add_post('/api/auxiliary-models/{test:test}', auxiliary_models)
    app.router.add_delete('/api/auxiliary-models/{service_id}', auxiliary_models)

    async def upload_attachment(request):
        return await save_attachment(request, paths.workspace)

    app.router.add_post('/api/attachments', upload_attachment)
    app.router.add_get('/api/workspace', workspace)
    app.router.add_get('/api/plugin-management', plugin_management)
    app.router.add_post('/api/plugin-management/{name}', plugin_management)
    app.router.add_get('/api/plugins', plugins)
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
    app.router.add_get('/api/schedules', schedules)
    app.router.add_post('/api/schedules', schedules)
    app.router.add_delete('/api/schedules/{schedule_id}', delete_schedule)
    app.router.add_route('GET', '/api/sessions/{session_id}', session_detail)
    app.router.add_route('PATCH', '/api/sessions/{session_id}', session_detail)
    app.router.add_route('DELETE', '/api/sessions/{session_id}', session_detail)
    app.router.add_get('/api/sessions/{session_id}/runs/{run_id}/file', workspace_file, allow_head=False)
    async def workbench_api(request):
        service = app_scope.get_service('web.workbench')
        handler = {'files': service.directory, 'preview': service.preview, 'terminal': service.terminal}
        return await handler[request.match_info['operation']](request)

    app.router.add_get('/api/workbench/{operation:files|preview|terminal}', workbench_api, allow_head=False)

    async def task_board_api(request):
        return await app_scope.get_service('web.task-board').handle(request)

    app.router.add_get('/api/workbench/task-board', task_board_api)
    app.router.add_put('/api/workbench/task-board', task_board_api)
    async def notifications(request):
        return await app_scope.get_service(NOTIFICATIONS).connect(request, sockets)

    app.router.add_get('/api/notifications', notifications)
    app.router.add_get('/api/ws', socket)
    app.router.add_post('/api/run', stream)
    discussion_updates = discussions(app, paths) if discussions else None
    async def creation_api(request):
        return await app_scope.get_service(CREATION).handle(request)

    app.router.add_get('/api/creation', creation_api)
    app.router.add_post('/api/creation', creation_api)
    app.router.add_get('/api/creation/{project_id}', creation_api)
    app.router.add_put('/api/creation/{project_id}', creation_api)

    async def materials_api(request):
        return await app_scope.get_service(MATERIALS).handle(request)

    app.router.add_get('/api/materials/knowledge', materials_api)
    app.router.add_get('/api/materials/knowledge/{operation:graph|filters}', materials_api)
    app.router.add_get(r'/api/materials/knowledge/{node_id:\d+}', materials_api)
    register_kkapps_routes(app, lambda: app_scope.get_service(APP_CATALOG),
                          lambda: app_scope.get_service(APP_STORAGE))
    register_evolution_routes(app, lambda: app_scope.get_service(EVOLUTION))
    if token := os.environ.get(PREVIEW_TOKEN):
        async def preview_identity(_request):
            return web.json_response({'token': token, 'label': os.environ.get(PREVIEW_LABEL, '')},
                                     headers={'Cache-Control': 'no-store'})

        app.router.add_get('/api/evolution-preview', preview_identity)
    app.router.add_get('/{path:.*}', asset)
    return app


async def serve(*, port, store, model_factory, agent_run, paths, inspection=None, session_factory=None, plugin_manager=None, discussions=None, logo=None):
    app = create_app(store=store, model_factory=model_factory, agent_run=agent_run, paths=paths, inspection=inspection,
                     session_factory=session_factory, plugin_manager=plugin_manager, discussions=discussions, logo=logo)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, host='0.0.0.0', port=port)
        await site.start()
        print(f'kkbot: http://127.0.0.1:{runner.addresses[0][1]}', flush=True)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
