"""Same-origin discussion endpoints mounted by the Web Server plugin."""
from aiohttp import web


def public_state(state):
    return {**state, 'materials': [
        {key: value for key, value in material.items() if key != 'content'}
        for material in state['materials']
    ]}


def install_routes(app, service):
    async def startup(_app):
        service.open()

    async def cleanup(_app):
        await service.close()

    async def payload(request):
        if not 0 < (request.content_length or 0) <= 65_536:
            raise ValueError('讨论请求大小无效')
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError('讨论格式无效')
        return data

    @web.middleware
    async def errors(request, handler):
        if not request.path.startswith('/api/discussions'):
            return await handler(request)
        try:
            response = await handler(request)
        except ValueError as exc:
            response = web.json_response({'error': str(exc)}, status=400)
        except KeyError:
            response = web.json_response({'error': '讨论不存在'}, status=404)
        except (RuntimeError, TimeoutError):
            response = web.json_response({'error': '模型请求失败，请检查模型配置或重试'}, status=502)
        response.headers['Cache-Control'] = 'no-store'
        return response

    async def index(request):
        if request.method == 'POST':
            return web.json_response(public_state(await service.create(await payload(request))), status=201)
        return web.json_response({'discussions': service.store.summaries()})

    async def generate(request):
        return web.json_response({'roles': await service.generate(await payload(request))})

    async def detail(request):
        state = service.store.get(request.match_info['discussion_id'])
        return web.json_response(public_state(state))

    async def resume(request):
        return web.json_response(public_state(service.resume(request.match_info['discussion_id'])))

    app.middlewares.append(errors)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    app.router.add_get('/api/discussions', index)
    app.router.add_post('/api/discussions', index)
    app.router.add_post('/api/discussions/roles', generate)
    app.router.add_get('/api/discussions/{discussion_id:[0-9a-f]{32}}', detail)
    app.router.add_post('/api/discussions/{discussion_id:[0-9a-f]{32}}/resume', resume)
