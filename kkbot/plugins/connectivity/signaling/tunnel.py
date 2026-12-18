"""Wrap a fixed mobile TLS endpoint in a bounded binary WebSocket stream."""
import asyncio
import socket

import aiohttp


async def tunnel(ws, context, session):
    loop = asyncio.get_running_loop()
    inside, outside = socket.socketpair()
    inside.setblocking(False)
    outside.setblocking(False)

    async def receive():
        async for frame in ws:
            if frame.type != aiohttp.WSMsgType.BINARY:
                break
            await loop.sock_sendall(outside, frame.data)

    async def transmit():
        while chunk := await loop.sock_recv(outside, 16384):
            await ws.send_bytes(chunk)

    async def serve():
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await loop.connect_accepted_socket(
            lambda: protocol, inside, ssl=context, ssl_handshake_timeout=10)
        try:
            await session(reader, asyncio.StreamWriter(transport, protocol, reader, loop))
        finally:
            # The transport owns inside. Once forwarding ends there is no
            # peer to complete TLS shutdown, so release it through asyncio.
            transport.abort()

    tasks = [asyncio.create_task(fn()) for fn in (receive, transmit, serve)]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        outside.close()
