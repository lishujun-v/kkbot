"""Background daemon lifecycle for the kkbot server.

``uv run kkbot start`` launches the server as a detached background process
(detached via a new session, so closing the terminal does not stop it) and
returns immediately. ``stop``/``restart``/``status``/``logs`` manage that
background process via a pidfile under ``~/.kkbot/``.

The actual server still runs the same foreground code path; it is just spawned
as a child with ``--foreground`` by the daemon controller.
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from .plugins.settings.paths import initialize

PIDFILE_NAME = 'kkbot.pid'
LOGFILE_NAME = 'kkbot.log'
DEFAULT_PORT = 8765
# How long the parent waits for the child to bind the port before giving up.
START_WAIT_SECONDS = 8.0


def _pidfile() -> Path:
    return initialize().root / PIDFILE_NAME


def _logfile() -> Path:
    return initialize().root / LOGFILE_NAME


def _read_pid() -> int | None:
    try:
        return int(_pidfile().read_text().strip())
    except (OSError, ValueError):
        return None


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Not ours, but it exists; treat as alive so we don't clobber it.
        return True
    return True


def _port_listening(port: int, host: str = '127.0.0.1') -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex((host, port)) == 0


def _child_command(port: int) -> list[str]:
    """Command line for the detached server child (foreground mode)."""
    script = Path(sys.executable).parent / 'kkbot'
    if script.exists():
        return [str(script), 'start', '--port', str(port), '--foreground']
    # Fallback when the console script is not on disk.
    return [
        sys.executable, '-c',
        'from kkbot.cli import main; main()',
        'start', '--port', str(port), '--foreground',
    ]


def _spawn(port: int) -> int:
    logfile = _logfile()
    log_fd = open(logfile, 'ab', buffering=0)
    try:
        proc = subprocess.Popen(
            _child_command(port),
            stdin=subprocess.DEVNULL,
            stdout=log_fd,
            stderr=log_fd,
            start_new_session=True,  # setsid: detach from the controlling terminal
            close_fds=True,
        )
    finally:
        log_fd.close()  # child inherited the fd; parent can close its copy
    return proc.pid


def cmd_start(port: int = DEFAULT_PORT) -> int:
    pid = _read_pid()
    if pid is not None and _is_alive(pid):
        print(f'kkbot 已在运行 (pid {pid})，如需重启请用 restart')
        return 0
    # Stale pidfile from a crashed run.
    try:
        _pidfile().unlink()
    except OSError:
        pass

    pid = _spawn(port)
    _pidfile().write_text(str(pid))

    deadline = time.monotonic() + START_WAIT_SECONDS
    while time.monotonic() < deadline:
        if not _is_alive(pid):
            print(f'⚠️ 子进程已退出，查看日志: tail -50 {_logfile()}')
            try:
                _pidfile().unlink()
            except OSError:
                pass
            return 1
        if _port_listening(port):
            print(f'✅ kkbot 已后台启动 (pid {pid})，监听 {port}')
            print(f'   日志: {_logfile()}')
            print(f'   管理: kkbot status | kkbot logs | kkbot stop | kkbot restart')
            return 0
        time.sleep(0.3)

    print(f'⚠️ 进程在跑但 {port} 还没监听，查看日志: tail -50 {_logfile()}')
    return 1


def cmd_stop() -> int:
    pid = _read_pid()
    if pid is None or not _is_alive(pid):
        print('kkbot 未运行')
        try:
            _pidfile().unlink()
        except OSError:
            pass
        return 0
    try:
        # pid is the session leader, so its PGID == pid; signal the whole group.
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    for _ in range(20):
        if not _is_alive(pid):
            break
        time.sleep(0.1)
    if _is_alive(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        _pidfile().unlink()
    except OSError:
        pass
    print('✅ kkbot 已停止')
    return 0


def cmd_status(port: int = DEFAULT_PORT) -> int:
    pid = _read_pid()
    if pid is None or not _is_alive(pid):
        print('未运行')
        return 1
    print(f'运行中 (pid {pid})')
    if _port_listening(port):
        print(f'监听 {port} 正常')
    else:
        print(f'⚠️ 进程在，但 {port} 未监听（可能仍在启动或已出错，看 logs）')
    return 0


def cmd_logs() -> int:
    logfile = _logfile()
    if not logfile.exists():
        print(f'无日志文件: {logfile}')
        return 1
    # Hand off to tail so Ctrl+C only stops following, not the server.
    try:
        subprocess.run(['tail', '-n', '200', '-f', str(logfile)])
    except KeyboardInterrupt:
        pass
    return 0


def cmd_restart(port: int = DEFAULT_PORT) -> int:
    cmd_stop()
    return cmd_start(port)
