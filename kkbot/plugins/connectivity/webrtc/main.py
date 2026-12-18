"""One ordered binary DataChannel per device. No audio or video tracks."""
import asyncio
import base64
import importlib.util

from ...base import BuiltinPlugin
from ..signaling import SIGNALING

WEBRTC = 'mobile.webrtc'


class ChannelReader(asyncio.StreamReader):
    def feed_chunk(self, chunk):
        if not isinstance(chunk, bytes) or len(chunk) > 16384 or len(self._buffer) + len(chunk) > 131072:
            raise ValueError
        self.feed_data(chunk)


class ChannelWriter:
    def __init__(self, channel, done):
        self.channel, self.done = channel, done
        self.transport = self

    def get_write_buffer_size(self):
        return self.channel.bufferedAmount

    def is_closing(self):
        return self.done.is_set() or self.channel.readyState != 'open'

    def write(self, data):
        for offset in range(0, len(data), 16384):
            self.channel.send(data[offset:offset+16384])

    async def drain(self):
        while not self.is_closing() and self.get_write_buffer_size() > 524288:
            await asyncio.sleep(.02)

    def close(self):
        self.done.set()


class Peer:
    def __init__(self, ice, session):
        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(**s) for s in ice]))
        self.done = asyncio.Event()
        self.session = session
        self.task = None
        self.pc.on('datachannel', self.channel)

        @self.pc.on('connectionstatechange')
        def changed():
            if self.pc.connectionState in ('closed', 'failed'):
                self.done.set()

        self.guard = asyncio.create_task(self.watch())

    async def watch(self):
        try:
            await asyncio.wait_for(self.done.wait(), 45)
        except asyncio.TimeoutError:
            if self.task:
                await self.done.wait()
        finally:
            if self.task:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            await self.pc.close()

    def channel(self, channel):
        if self.task or channel.label != 'kkbot/1' or not channel.ordered:
            channel.close()
            return
        reader = ChannelReader()
        writer = ChannelWriter(channel, self.done)
        channel.on('close', writer.close)

        @channel.on('message')
        def received(chunk):
            try:
                reader.feed_chunk(chunk)
            except ValueError:
                writer.close()

        self.task = asyncio.create_task(self.session(reader, writer))
        self.task.add_done_callback(lambda _: writer.close())

    async def negotiate(self, sdp):
        from aiortc import RTCSessionDescription
        if [line.split()[0] for line in sdp.splitlines() if line.startswith('m=')] != ['m=application']:
            raise ValueError
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type='offer'))
        await self.pc.setLocalDescription(await self.pc.createAnswer())
        return self.pc.localDescription.sdp

    async def close(self):
        self.done.set()
        await self.guard


class Remote:
    def __init__(self, signaling):
        self.signal = signaling
        self.listeners = {}
        self.peers = {}

    @property
    def status(self):
        if not self.signal.url:
            return None
        if not self.signal.configured:
            return '请检查 WSS 地址和连接密钥'
        if not importlib.util.find_spec('aiortc'):
            return '请安装 remote 依赖'
        if not self.listeners:
            return '等待设备同步'
        count = len(self.listeners)
        relay = '中继就绪' if len(self.signal.relays) == count else f'中继连接中 ({len(self.signal.relays)}/{count})'
        rtc = '信令已连接' if len(self.signal.connected) == count else '信令连接中'
        return f'{relay} · {rtc}'

    def register(self, key, secret, session, context):
        if not self.signal.configured or not importlib.util.find_spec('aiortc'):
            return None

        async def answer(sdp, ice):
            previous = self.peers.pop(key, None)
            if previous:
                await previous.close()
            peer = self.peers[key] = Peer(ice, session)
            try:
                return await peer.negotiate(sdp)
            except Exception as exc:
                await peer.close()
                raise ValueError('Invalid WebRTC offer') from exc

        if key not in self.listeners:
            self.listeners[key] = (
                asyncio.create_task(self.signal.listen(secret, answer)),
                asyncio.create_task(self.signal.listen(secret, None, tls=(context, session))),
            )
        return dict(url=self.signal.url, secret=base64.b64encode(secret).decode())

    async def revoke(self, key):
        listener = self.listeners.pop(key, None)
        if listener:
            for task in listener:
                task.cancel()
            await asyncio.gather(*listener, return_exceptions=True)
        peer = self.peers.pop(key, None)
        if peer:
            await peer.close()

    async def close(self):
        for key in list(self.listeners):
            await self.revoke(key)


class WebRTCPlugin(BuiltinPlugin):
    name = 'mobile-webrtc'
    requires = (SIGNALING,)
    provides = (WEBRTC,)

    def setup(self, ctx):
        remote = Remote(ctx.get(SIGNALING))
        ctx.provide(WEBRTC, remote)
        ctx.effect(remote.close)


Plugin = WebRTCPlugin
