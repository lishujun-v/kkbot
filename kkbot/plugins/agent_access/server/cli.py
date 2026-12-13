"""Start the Agent API without the desktop web server."""
from importlib.resources import files
from pathlib import Path

from aiohttp import web

from ....cordis import Runtime
from ...loader import load_plugin_registry, mount_plugins
from . import SERVER


async def application(registry):
    runtime = Runtime()
    try:
        await mount_plugins(runtime, load_plugin_registry(registry))
        app = runtime.get_service(SERVER)()
    except BaseException:
        await runtime.close()
        raise

    async def close(_app):
        await runtime.close()

    app.on_cleanup.append(close)
    return app


def serve(args):
    registry = Path(args.registry) if args.registry else files(__package__).joinpath('plugins.yaml')
    web.run_app(application(registry), host=args.host, port=args.port, handler_cancellation=True)
