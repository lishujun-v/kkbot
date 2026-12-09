"""Interactive PTY owned by a single Workbench WebSocket."""
import asyncio
import errno
import json
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path

from aiohttp import WSMsgType, web

from .files import open_directory


async def fd_ready(fd, *, write=False, until=None):
    loop = asyncio.get_running_loop()
    ready = loop.create_future()

    def wake():
        if not ready.done():
            ready.set_result(None)

    register, remove = (loop.add_writer, loop.remove_writer) if write else (loop.add_reader, loop.remove_reader)
    register(fd, wake)
    try:
        if until is None:
            await ready
        else:
            await asyncio.wait((ready, until), return_when=asyncio.FIRST_COMPLETED)
    finally:
        remove(fd)


class Terminal:
    def __init__(self):
        self.fd = None
        self.proc = None

    def resize(self, cols, rows):
        import fcntl
        import struct
        import termios
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))

    async def start(self, workspace, cols, rows):
        master, slave = os.openpty()
        self.fd = master
        try:
            os.set_blocking(self.fd, False)
            self.resize(cols, rows)
            env = {key: os.environ[key] for key in ('HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR') if key in os.environ}
            env.update(TERM='xterm-256color', SHELL='/bin/bash', HISTFILE='/dev/null', BASH_SILENCE_DEPRECATION_WARNING='1',
                       PATH=os.pathsep.join((str(Path(sys.prefix) / 'bin'), '/usr/local/bin', '/opt/homebrew/bin',
                                             '/usr/bin', '/bin', '/usr/sbin', '/sbin')))
            if sys.prefix != sys.base_prefix:
                env['VIRTUAL_ENV'] = sys.prefix
            with open_directory(workspace) as cwd:
                spawning = asyncio.create_task(asyncio.create_subprocess_exec(
                    sys.executable, '-I', str(Path(__file__).with_name('pty_child.py')), str(cwd),
                    pass_fds=(cwd,), stdin=slave, stdout=slave, stderr=slave, start_new_session=True, env=env))
                try:
                    self.proc = await asyncio.shield(spawning)
                except asyncio.CancelledError:
                    self.proc = await spawning
                    raise
        finally:
            os.close(slave)

    async def read(self, exited):
        while True:
            try:
                return os.read(self.fd, 16384)
            except BlockingIOError:
                if exited.done():
                    return b''
                await fd_ready(self.fd, until=exited)
            except OSError as exc:
                if exc.errno == errno.EIO:  # PTY slave closed
                    return b''
                raise

    async def write(self, data):
        while data:
            try:
                data = data[os.write(self.fd, data):]
            except BlockingIOError:
                await fd_ready(self.fd, write=True)

    async def close(self):
        if self.fd is not None:
            os.close(self.fd)  # Kernel hangup signals the foreground job.
            self.fd = None
        if self.proc and self.proc.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGHUP)
            try:
                await asyncio.wait_for(self.proc.wait(), 1)
            except asyncio.TimeoutError:
                with suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
                await self.proc.wait()


def dimensions(cols, rows):
    if type(cols) is not int or type(rows) is not int or not (2 <= cols <= 400 and 2 <= rows <= 200):
        raise ValueError
    return cols, rows


async def bridge(ws, terminal):
    ack = asyncio.Event()
    inputs = asyncio.Queue(maxsize=16)
    exited = asyncio.create_task(terminal.proc.wait())

    async def read_output():
        while chunk := await terminal.read(exited):
            ack.clear()
            await ws.send_bytes(chunk)
            await asyncio.wait_for(ack.wait(), 30)
        # A deliberately closed slave can precede shell exit.
        try:
            code = await asyncio.wait_for(asyncio.shield(exited), 1)
        except asyncio.TimeoutError:
            code = None
        await ws.send_json({'type': 'exit', 'code': code})

    async def write_input():
        while True:
            await terminal.write(await inputs.get())

    async def receive():
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                return
            event = json.loads(message.data)
            if not isinstance(event, dict):
                raise ValueError
            kind = event.get('type')
            if kind == 'ack':
                ack.set()
            elif kind == 'input' and isinstance(event.get('data'), str):
                inputs.put_nowait(event['data'].encode())
            elif kind == 'resize':
                terminal.resize(*dimensions(event.get('cols'), event.get('rows')))
            else:
                raise ValueError

    tasks = [asyncio.create_task(coro()) for coro in (read_output, write_input, receive)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        tasks.append(exited)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Terminals:
    def __init__(self):
        self.sockets = set()
        self.closing = False

    async def connect(self, request, workspace):
        try:
            cols, rows = dimensions(int(request.query.get('cols', '80')), int(request.query.get('rows', '24')))
        except ValueError:
            raise web.HTTPBadRequest(text='终端尺寸无效') from None
        if self.closing or len(self.sockets) >= 4:
            raise web.HTTPServiceUnavailable(text='终端连接数已达上限')
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=65536, compress=False)
        self.sockets.add(ws)
        terminal = Terminal()
        try:
            await ws.prepare(request)
            await terminal.start(workspace, cols, rows)
            await ws.send_json({'type': 'ready'})
            await bridge(ws, terminal)
        except (ConnectionError, asyncio.CancelledError):
            raise
        except (OSError, ValueError, asyncio.QueueFull, asyncio.TimeoutError, NotImplementedError, ImportError):
            if ws.prepared and not ws.closed:
                with suppress(ConnectionError):
                    await ws.send_json({'type': 'error', 'message': '终端已断开，请重新启动。'})
        finally:
            try:
                await terminal.close()
                if ws.prepared:
                    await ws.close()
            finally:
                self.sockets.discard(ws)
        return ws

    async def close(self):
        self.closing = True
        await asyncio.gather(*(ws.close(code=1001) for ws in self.sockets if ws.prepared))
