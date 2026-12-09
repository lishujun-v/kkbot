from contextlib import asynccontextmanager

from aiohttp import web


@asynccontextmanager
async def running_app(app):
    """Run aiohttp startup and cleanup without binding a listening socket."""
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        yield
    finally:
        await runner.cleanup()
