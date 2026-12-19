"""Opt-in LAN and USB transports. Only the loopback desktop API can manage pairing."""
import asyncio
import ipaddress
import json
import secrets
import sqlite3
import time

import ifaddr
from aiohttp import web
from cryptography.exceptions import InvalidSignature

from ...base import BuiltinPlugin
from ...observability.logging import get_logger
from . import usb
from ..webrtc import WEBRTC
from ..catalog import DIRECTORIES
from ..devices import DEVICES, PERMISSIONS
from ..gateway import GATEWAY
from ..push import PUSH
from ..pairing import PAIRING

TRANSPORT = 'mobile.transport'
AVAILABLE = tuple(field for field in PERMISSIONS if field not in ('directory', 'workspace_read', 'workspaces') or DIRECTORIES)
PERMISSION_ACTIONS = {f'set_{field}' for field in AVAILABLE}
LAN = tuple(map(ipaddress.ip_network, ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12')))


def addresses():
    return list(dict.fromkeys(ip.ip for adapter in ifaddr.get_adapters() for ip in adapter.ips
                              if ip.is_IPv4 and any(ipaddress.ip_address(ip.ip) in net for net in LAN)))


class Transport:
    def __init__(self, devices, pairing, gateway, remote=None, *, push):
        self.push = push
        self.remote = remote
        self.host = None
        self.lan = None
        self.devices, self.pairing, self.gateway = devices, pairing, gateway
        self.server = None
        self.cable = None
        self.online = {}
        self.tasks = set()
        self.lock = asyncio.Lock()

    @property
    def enabled(self):
        return self.host is not None

    async def close(self):
        self.host = None
        self.push.clear()
        self.pairing.reset()
        if self.remote:
            await self.remote.close()
        self.lan = None
        if self.cable:
            await self.cable.close()
            self.cable = None
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def register(self, key):
        if self.remote and self.remote.signal.configured:
            async def session(reader, writer):
                await self._session(reader, writer, expected=key)
            return self.remote.register(key, self.devices.route_secret(key), session, self.context)

    async def restore(self):
        try:
            settings = self.devices.transport_settings()
            if settings:
                await self.listen(settings['host'], fallback=settings['fallback'], restoring=True)
        except (ValueError, OSError, sqlite3.Error):
            get_logger(__name__).exception('Cannot restore device connections')
            await self.close()

    async def listen(self, host, port=49179, fallback=None, *, restoring=False):
        if self.enabled:
            raise ValueError
        wired = host == 'usb' and (usb.available() or restoring)
        lan = fallback if wired else host
        context, self.pin = self.devices.identity()
        self.context = context
        if not wired or lan:
            try:
                if lan not in addresses():
                    raise ValueError('请选择本机的局域网地址')
                self.server = await asyncio.start_server(self.client, lan, port, ssl=context,
                                                         ssl_handshake_timeout=6, limit=65536)
                self.lan, port = self.server.sockets[0].getsockname()[:2]
            except (ValueError, OSError):
                if not restoring:
                    raise
                # Never bind a different interface or block outbound relay registration.
                get_logger(__name__).warning('Saved LAN listener unavailable at startup')
        self.host, self.port = host, usb.PORT if wired else port
        if wired:
            self.cable = usb.UsbLink(context, self._wired)
        for device in self.devices.entries(self.online):
            self.register(device['id'])

    async def _wired(self, reader, writer):
        # A replacement connection must only cancel the session, never the USB supervisor.
        await asyncio.gather(self._session(reader, writer), return_exceptions=True)

    async def client(self, reader, writer):
        address = ipaddress.ip_address(writer.get_extra_info('peername')[0])
        if not self.server or len(self.tasks) >= 24 or not any(address in net for net in LAN):
            writer.close()
            return
        try:
            await self._session(reader, writer)
        except asyncio.CancelledError:
            # Replacing a peer is normal shutdown for the start_server callback.
            return

    async def _session(self, reader, writer, expected=None):
        task = asyncio.current_task()
        key = peer = None

        def send(data):
            if writer.is_closing() or writer.transport.get_write_buffer_size() > 2**20:
                writer.close()
                raise ConnectionError
            writer.write(json.dumps(data, ensure_ascii=False).encode() + b'\n')

        async def receive(timeout):
            raw = await asyncio.wait_for(reader.readline(), timeout)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            return data

        try:
            self.tasks.add(task)
            challenge = secrets.token_hex(32)
            send(dict(type='challenge', v=1, challenge=challenge))
            hello = await receive(12)
            if expected and (hello.get('id') != expected or hello.get('token')):
                raise ValueError
            key = await self.pairing.authenticate(hello, challenge, send)
            if not key or not self.devices.grant(key):
                send(dict(type='denied'))
                return
            if key in self.online:
                self.online[key].cancel()
            self.online[key] = task
            self.devices.seen(key)
            peer = self.gateway(key, send)
            routes = dict(usb=bool(self.cable), lan=self.lan, remote=self.register(key))
            grant = self.devices.grant(key)
            send(dict(type='ready', push=self.push.environment, history=True, routes=routes, stop=bool(grant['stop']),
                      **{field: bool(grant[field]) for field in AVAILABLE}))
            while self.online.get(key) is task:
                msg = await receive(90)
                if msg == {'type': 'ping'}:
                    send(dict(type='pong'))
                else:
                    try:
                        await peer.command(msg)
                    except (KeyError, ValueError, TypeError):
                        send(dict(type='failed', text='操作无效、任务忙或权限不足'))
                await writer.drain()
        except (KeyError, ValueError, TypeError, RecursionError, InvalidSignature, OSError, asyncio.TimeoutError):
            pass
        finally:
            if peer:
                peer.connection.close()
            if self.online.get(key) is task:
                del self.online[key]
            self.tasks.discard(task)
            writer.close()

    async def manage(self, request):
        if request.headers.get('X-KKBot-Devices') != '1':
            raise web.HTTPForbidden()
        data = await request.json()
        async with self.lock:
            try:
                action = data['action']
                if action == 'enable':
                    await self.listen(data['host'], fallback=data.get('fallback'))
                    try:
                        self.devices.save_transport(self.host, self.lan if self.cable else None)
                    except sqlite3.Error:
                        await self.close()
                        raise
                elif action == 'disable':
                    self.devices.save_transport()
                    await self.close()
                elif action == 'invite' and (self.server or self.cable):
                    self.pairing.invite(self.host, self.port, self.pin)
                elif action in ('approve', 'deny'):
                    self.pairing.decide(data['ticket'], action == 'approve', data.get('stop') is True)
                elif action in PERMISSION_ACTIONS:
                    key = data['id']
                    self.devices.set_permission(key, action[4:], data['enabled'])
                    if key in self.online:
                        self.online.pop(key).cancel()  # Renegotiate capabilities on reconnect.
                elif action == 'revoke':
                    key = data['id']
                    self.devices.revoke(key)
                    self.push.clear(key)
                    if self.remote:
                        await self.remote.revoke(key)
                    if key in self.online:
                        task = self.online.pop(key)
                        task.cancel()
                elif action != 'status':
                    raise ValueError
            except (TypeError, KeyError, ValueError, OSError, sqlite3.Error):
                raise web.HTTPBadRequest(text='操作失败，请检查网卡、端口占用或配对有效期') from None
            pairing = self.pairing
            if time.time() >= pairing.until:
                pairing.reset()
            devices = self.devices.entries(self.online)
            return web.json_response(dict(permissions=AVAILABLE, addresses=addresses(), host=self.host,
                                          local_ready=bool(self.server or self.cable),
                                          fallback=self.lan, remote=self.remote.status if self.remote else None,
                                          usb=usb.available(), usb_status=self.cable.status if self.cable else None,
                                          qr=pairing.qr, offer=pairing.offer, devices=devices,
                                          ttl=max(0, int(pairing.until-time.time()))),
                                     headers={'Cache-Control': 'no-store'})


class TransportPlugin(BuiltinPlugin):
    name = 'mobile-transport'
    requires = (DEVICES, PAIRING, GATEWAY, WEBRTC, PUSH)
    provides = (TRANSPORT,)
    web_routes = (('POST', '/api/mobile/devices', TRANSPORT, 'manage'),)

    async def setup(self, ctx):
        service = Transport(ctx.get(DEVICES), ctx.get(PAIRING), ctx.get(GATEWAY), ctx.get(WEBRTC), push=ctx.get(PUSH))
        ctx.provide(TRANSPORT, service)
        ctx.effect(service.close)
        await service.restore()


Plugin = TransportPlugin
