"""Same-origin transport for the self-improvement workflow."""
import json
import subprocess

from aiohttp import web

API = '/api/evolution'
TASK_ACTIONS = 'select_goals|stop|admit|remove|retry|run|approve|answer'
VERSION_ACTIONS = 'diff|preview|close_preview|rework|reject|accept|revert'


def register_routes(app, get_service):
    async def handle(request):
        if request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            raise web.HTTPForbidden()
        queue = get_service()
        params = request.match_info
        try:
            if request.method != 'GET':
                if queue.preview_instance:
                    raise ValueError('试用实例中的后台执行已关闭')
                data = await request.json()
                if not isinstance(data, dict):
                    raise ValueError('请求格式无效')
            if version := params.get('version'):
                action = params['version_action']
                result = await queue.version_action(params['task_id'], int(version), action,
                                                    {} if request.method == 'GET' else data)
            elif action := params.get('task_action'):
                queue.task_action(params['task_id'], action, data)
                result = {'ok': True}
            elif task_id := params.get('task_id'):
                if attempt := params.get('attempt'):
                    if filename := params.get('filename'):
                        file = queue.evidence(task_id, attempt, filename)
                        return web.FileResponse(file, headers={'Cache-Control': 'no-store',
                                                              'X-Content-Type-Options': 'nosniff',
                                                              'Content-Type': 'image/png'})
                    after = int(request.query.get('after', '0'))
                    if not 0 <= after < 2**63:
                        raise ValueError('事件位置无效')
                    result = {'events': queue.events(task_id, attempt, after)}
                else:
                    result = queue.detail(task_id)
            elif request.path == API + '/indicator':
                result = queue.indicator()
            elif request.path == API + '/preferences':
                result = queue.set_preferences(data)
            elif request.path == API + '/order':
                queue.reorder(data.get('ids'))
                result = {'ok': True}
            elif request.method == 'POST':
                return web.json_response(await queue.create(data), status=201)
            else:
                result = await queue.overview()
            return web.json_response(result, headers={'Cache-Control': 'no-store'})
        except KeyError as exc:
            return web.json_response({'error': str(exc.args[0])}, status=404)
        except (ValueError, TypeError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)

    app.router.add_get(API, handle)
    app.router.add_post(API, handle)
    app.router.add_get(API + '/indicator', handle)
    app.router.add_put(API + '/preferences', handle)
    app.router.add_put(API + '/order', handle)
    app.router.add_get(API + '/{task_id}', handle)
    app.router.add_get(API + '/{task_id}/attempts/{attempt}', handle)
    app.router.add_get(API + r'/{task_id}/attempts/{attempt}/evidence/{filename:[0-9a-f]{32}\.png}', handle)
    app.router.add_post(API + '/{task_id}/{task_action:' + TASK_ACTIONS + '}', handle)
    app.router.add_get(API + r'/{task_id}/versions/{version:\d+}/{version_action:diff}', handle)
    app.router.add_post(API + r'/{task_id}/versions/{version:\d+}/{version_action:' + VERSION_ACTIONS + '}', handle)
