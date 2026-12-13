"""Cordis service for the local KKApps catalog."""
import asyncio

from ..observability.logging import get_logger
from ..base import BuiltinPlugin
from .catalog import AppCatalog
from .storage import AppStorage

APP_CATALOG = 'web.kkapps'
APP_STORAGE = 'web.kkapps.storage'
log = get_logger(__name__)


class KKAppsPlugin(BuiltinPlugin):
    name = 'kkapps'
    provides = (APP_CATALOG, APP_STORAGE)

    def __init__(self, config, *, apps):
        super().__init__(config)
        self.catalog = AppCatalog(apps)
        self.storage = AppStorage(apps.parent / 'app-data')

    async def setup(self, ctx):
        try:
            self.catalog.root.mkdir(mode=0o700, exist_ok=True)
        except OSError:
            log.opt(exception=True).warning('Could not initialize the KKApps directory')
        catalog = await asyncio.to_thread(self.catalog.scan)
        log.info('KKApps catalog initialized: {} apps, {} issues', len(catalog['apps']), len(catalog['issues']))
        ctx.provide(APP_CATALOG, self.catalog)
        ctx.provide(APP_STORAGE, self.storage)
