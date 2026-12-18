"""macOS USB transport. Only dial the fixed KKBot port on physical devices."""
import asyncio
import plistlib
import socket
import struct
import sys
from pathlib import Path

MUX = '/var/run/usbmuxd'
PORT = 49179
_HEADER = struct.Struct('<IIII')


def available():
    return sys.platform == 'darwin' and Path(MUX).is_socket()


async def _read(sock, count):
    buf = bytearray()
    while len(buf) < count:
        part = await asyncio.get_running_loop().sock_recv(sock, count - len(buf))
        if not part:
            raise ConnectionError('usbmuxd disconnected')
        buf.extend(part)
    return bytes(buf)


async def _request(sock, kind, **fields):
    loop = asyncio.get_running_loop()
    await loop.sock_connect(sock, MUX)
    payload = plistlib.dumps(dict(MessageType=kind, ClientVersionString='KKBot',
                                 ProgName='kkbot', kLibUSBMuxVersion=3, **fields))
    await loop.sock_sendall(sock, _HEADER.pack(len(payload) + 16, 1, 8, 1) + payload)
    size, version, packet, tag = _HEADER.unpack(await _read(sock, 16))
    if not 16 < size <= 1048576 or (version, packet, tag) != (1, 8, 1):
        raise ConnectionError('Invalid usbmuxd reply')
    return plistlib.loads(await _read(sock, size - 16))


async def devices():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.setblocking(False)
        response = await asyncio.wait_for(_request(sock, 'ListDevices'), 3)
    return [item['DeviceID'] for item in response.get('DeviceList', [])
            if item['Properties'].get('ConnectionType') == 'USB']


async def _connect(device, context):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.setblocking(False)
    try:
        result = await asyncio.wait_for(_request(sock, 'Connect', DeviceID=device,
                                                 PortNumber=socket.htons(PORT)), 3)
        if result.get('Number') != 0:
            raise ConnectionRefusedError
        # The physical connection is reversed. Keep the desktop as TLS server.
        reader = asyncio.StreamReader(limit=65536)
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await asyncio.get_running_loop().connect_accepted_socket(
            lambda: protocol, sock, ssl=context, ssl_handshake_timeout=6)
        return reader, asyncio.StreamWriter(transport, protocol, reader, asyncio.get_running_loop())
    except BaseException:
        sock.close()
        raise


class UsbLink:
    """One attached phone at a time, retry after cable reconnect or app resume."""
    def __init__(self, context, handle):
        self.context = context
        self.handle = handle
        self.status = '正在检查 USB 连接'
        self.writer = None
        self.task = asyncio.create_task(self._run())

    def disconnect(self):
        if self.writer:
            self.writer.close()

    async def close(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def _run(self):
        while True:
            try:
                attached = await devices()
                if not attached:
                    self.status = '请用数据线连接 iPhone 并信任此 Mac'
                elif len(attached) > 1:
                    self.status = '请只连接一台 iPhone'
                else:
                    self.status = '已检测到 USB 设备，等待手机端连接'
                    reader, writer = await _connect(attached[0], self.context)
                    self.status = 'USB 加密连接已建立'
                    self.writer = writer
                    try:
                        await self.handle(reader, writer)
                    finally:
                        self.writer = None
            except ConnectionRefusedError:
                self.status = '已检测到 USB 设备，等待手机端连接'
            except (OSError, asyncio.TimeoutError, plistlib.InvalidFileException):
                self.status = 'USB 连接中断，正在重试'
            await asyncio.sleep(1)
