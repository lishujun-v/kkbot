"""Publish the app catalog and sandboxed package resources."""
import asyncio
import json
import mimetypes
import re
import sqlite3
from pathlib import Path

from aiohttp import web

from ..observability.logging import get_logger
from .catalog import ManifestError
from .storage import LIMIT, encode

ASSET_ROUTE = 'kkapps-content'
STORAGE_ROUTE = 'kkapps-storage'
PREVIEW_PARAM = 'kkbot_preview'
BRIDGE = '/plugins/kkapps/frame-bridge.js'
VIEW_SCRIPT = '/plugins/kkapps/frame-context.js'
STORAGE_SCRIPT = '/plugins/kkapps/storage.js'
PREVIEW_ID = re.compile(r'[a-f0-9]{32}')
HTML_SPACE = rb'(?:\s|<!--(?:(?!-->).)*-->)*'
HTML_PROLOGUE = re.compile(rb'(?:\xef\xbb\xbf)?' + HTML_SPACE + rb'<!doctype[^>]*>', re.I | re.S)
HTML_HEAD = re.compile(HTML_SPACE + rb'(?:<html\b[^>]*>' + HTML_SPACE + rb')?<head\b[^>]*>', re.I | re.S)
CACHE_HEADERS = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
log = get_logger(__name__)


def storage_path(app_id):
    return f'/kkapps-storage/{app_id}'


def resource_headers(request, preview=False, storage=False):
    origin = 'http://' + request.host  # Validated by the local server middleware.
    app_id = request.match_info['app_id']
    prefix = f'{origin}/kkapps-content/{app_id}/web/'
    bridge = f' {origin}{BRIDGE if preview else VIEW_SCRIPT}'
    storage_script = f' {origin}{STORAGE_SCRIPT}' if storage else ''
    storage_connect = f' {origin}{storage_path(app_id)}' if storage else ''
    return {
        **CACHE_HEADERS,
        **({} if storage else {'Access-Control-Allow-Origin': '*'}),
        'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy': '; '.join((
            'sandbox allow-scripts', "default-src 'none'", "base-uri 'none'",
            "form-action 'none'", f'frame-ancestors {origin}',
            f"script-src {prefix}{bridge}{storage_script} 'unsafe-inline' 'wasm-unsafe-eval'",
            f"style-src {prefix} 'unsafe-inline'",
            f'img-src {prefix} data: blob:', f'font-src {prefix} data:',
            f'media-src {prefix} blob:', f'connect-src {prefix}{storage_connect}',
        )),
    }


def register_routes(app, resolve_catalog, resolve_storage):
    async def listing(_request):
        return web.json_response(await asyncio.to_thread(resolve_catalog().scan), headers=CACHE_HEADERS)

    async def save(request):
        if request.headers.get('Origin') != 'null' or request.content_type != 'text/plain':
            raise web.HTTPForbidden()
        raw = bytearray()
        async for chunk in request.content.iter_chunked(64 * 1024):
            raw.extend(chunk)
            if len(raw) > LIMIT + 1024:
                raise web.HTTPRequestEntityTooLarge(max_size=LIMIT + 1024, actual_size=len(raw))
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            raise web.HTTPBadRequest() from None
        if not isinstance(payload, list) or len(payload) != 4:
            raise web.HTTPBadRequest()
        token, operation, key, value = payload
        storage = resolve_storage()
        app_id = request.match_info['app_id']
        if not storage.authorized(app_id, token):
            raise web.HTTPForbidden()
        if operation not in ('set', 'remove', 'clear') or not isinstance(key, str) or not isinstance(value, str):
            raise web.HTTPBadRequest()
        try:
            await asyncio.to_thread(resolve_catalog().describe, app_id)
            saved = await asyncio.to_thread(storage.change, app_id, operation, key, value)
        except (ManifestError, FileNotFoundError):
            raise web.HTTPNotFound() from None
        except (OSError, sqlite3.Error, ValueError):
            log.exception('Failed to persist KKApps storage for {}', app_id)
            raise web.HTTPServiceUnavailable() from None
        return web.Response(status=204 if saved else 413,
                            headers={**CACHE_HEADERS, 'Access-Control-Allow-Origin': 'null'})

    async def asset(request):
        resource = request.match_info.get('resource')
        app_id = request.match_info['app_id']
        # Resolve and own the stream in the request task so cancellation cannot
        # drop an open descriptor returned by a background worker.
        nonce = request.query.get(PREVIEW_PARAM)
        preview = nonce is not None
        # Public resource fetches must never receive the document's storage
        # snapshot or write token. Browser document navigations have no Origin.
        document = (request.headers.get('Origin') is None
                    and request.headers.get('Sec-Fetch-Dest') in (None, 'document', 'iframe', 'frame'))
        if preview and (not document or resource is None or not PREVIEW_ID.fullmatch(nonce)):
            raise web.HTTPNotFound()
        try:
            stream, mime = resolve_catalog().open_asset(app_id, resource, preview=preview)
        except (ManifestError, OSError, RecursionError):
            raise web.HTTPNotFound() from None
        with stream:
            if mime is None:
                suffix = Path(resource).suffix.lower()
                if suffix in ('.js', '.mjs'):
                    mime = 'text/javascript'
                elif suffix == '.wasm':
                    mime = 'application/wasm'
                else:
                    mime = mimetypes.guess_type(resource)[0] or 'application/octet-stream'
            bootstrap = b''
            storage_enabled = False
            if document and mime == 'text/html':
                storage = resolve_storage()
                try:
                    state = await asyncio.to_thread(storage.read, app_id)
                except (OSError, sqlite3.Error, ValueError):
                    log.exception('Failed to open KKApps storage for {}', app_id)
                else:
                    config = encode([storage_path(app_id), storage.token(app_id), LIMIT, state])
                    config = config.replace(b'<', b'\\u003c')
                    bootstrap = (b'<script type="application/json">' + config + b'</script>'
                                 + f'<script src="{STORAGE_SCRIPT}"></script>'.encode('ascii'))
                    storage_enabled = True
                if not preview:
                    bootstrap += f'<script src="{VIEW_SCRIPT}"></script>'.encode('ascii')
            if preview:
                bootstrap += f'<script src="{BRIDGE}"></script>'.encode('ascii')
            response = web.StreamResponse(headers=resource_headers(request, preview, storage_enabled))
            response.content_type = mime
            if mime.startswith('text/') or mime == 'application/json':
                response.charset = 'utf-8'
            await response.prepare(request)
            if request.method != 'HEAD':
                if bootstrap:
                    head = await asyncio.to_thread(stream.read, 64 * 1024)
                    prologue = HTML_PROLOGUE.match(head)
                    offset = prologue.end() if prologue else (3 if head.startswith(b'\xef\xbb\xbf') else 0)
                    start = HTML_HEAD.match(head, offset)
                    if start:
                        offset = start.end()
                    await response.write(head[:offset] + bootstrap + head[offset:])
                while chunk := await asyncio.to_thread(stream.read, 128 * 1024):
                    await response.write(chunk)
            await response.write_eof()
        return response

    app.router.add_get('/api/kkapps', listing)
    app.router.add_post('/kkapps-storage/{app_id}', save, name=STORAGE_ROUTE)
    app.router.add_get('/kkapps-content/{app_id}/icon', asset, name='kkapps-icon')
    app.router.add_get('/kkapps-content/{app_id}/web/{resource:.+}', asset, name=ASSET_ROUTE)
