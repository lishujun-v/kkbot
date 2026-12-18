"""Command-line lifecycle for the local application."""
import argparse
import asyncio
import subprocess
from .plugins.observability.logging import configure as configure_logging
from .plugins.plugin_manager.packages import install
from .cordis import Runtime
from .plugins.loader import load_plugin_registry, mount_plugins
from .plugins.settings.paths import initialize


async def start(port, *, desktop=False):
    runtime = Runtime()
    try:
        paths = initialize()
        await mount_plugins(runtime, load_plugin_registry(paths.plugins))
        if desktop:
            await runtime.get_service('desktop.launch')(port)
        else:
            await runtime.get_service('server')(port)
    finally:
        await runtime.close()


def main():
    parser = argparse.ArgumentParser(prog='kkbot')
    sub = parser.add_subparsers(dest='command', required=True)
    start_parser = sub.add_parser('start', help='后台启动 agent 服务和 Web UI')
    start_parser.add_argument('--port', type=int, default=8765)
    start_parser.add_argument('--foreground', action='store_true', help=argparse.SUPPRESS)
    desktop = sub.add_parser('desktop', help='Run the private Electron backend over stdio')
    desktop.set_defaults(port=0)
    api = sub.add_parser('agent-serve', help='Start the standalone Agent API')
    api.add_argument('--host', default='127.0.0.1')
    api.add_argument('--port', type=int, default=8766)
    api.add_argument('--registry', help='Agent service plugin registry YAML')
    sub.add_parser('stop', help='停止后台服务')
    restart_parser = sub.add_parser('restart', help='重启后台服务')
    restart_parser.add_argument('--port', type=int, default=8765)
    sub.add_parser('status', help='查看后台服务状态')
    sub.add_parser('logs', help='实时跟踪后台服务日志（Ctrl+C 仅退出查看）')
    plugins = sub.add_parser('plugin').add_subparsers(dest='action', required=True)
    add = plugins.add_parser('add', help='Install skills from a Claude plugin marketplace')
    add.add_argument('source', help='GitHub owner/repo or local marketplace directory')
    add.add_argument('--plugin', help='Plugin name when the marketplace contains multiple plugins')
    apps = sub.add_parser('app').add_subparsers(dest='action', required=True)
    validate = apps.add_parser('validate', help='Validate a local KKApps package')
    validate.add_argument('directory', help='Directory containing app.yaml')
    args = parser.parse_args()
    if args.command in {'start', 'desktop', 'agent-serve'}:
        # The logging plugin re-applies the user's configuration when it mounts;
        # configuring here as well keeps output before the runtime mounts formatted.
        configure_logging()
    if args.command == 'agent-serve':
        from .plugins.agent_access.server.cli import serve
        serve(args)
        return
    if args.command == 'app':
        from pathlib import Path
        from .plugins.kkapps.catalog import validate_app
        try:
            app = validate_app(Path(args.directory).expanduser())
        except (OSError, ValueError) as exc:
            parser.exit(1, f'应用验证失败：{exc}\n')
        print(f'清单验证通过：{app.name} ({app.id}, {app.version})')
        return
    if args.command == 'plugin':
        try:
            target = install(initialize().root / 'plugins', args.source, args.plugin)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            parser.exit(1, f'插件安装失败：{exc}\n')
        print(f'已安装并启用 {target.name}，位置 {target}')
        return
    if args.command == 'start' and not args.foreground:
        from . import daemon
        parser.exit(daemon.cmd_start(args.port))
    if args.command == 'stop':
        from . import daemon
        parser.exit(daemon.cmd_stop())
    if args.command == 'restart':
        from . import daemon
        parser.exit(daemon.cmd_restart(args.port))
    if args.command == 'status':
        from . import daemon
        parser.exit(daemon.cmd_status())
    if args.command == 'logs':
        from . import daemon
        parser.exit(daemon.cmd_logs())
    if args.command in {'start', 'desktop'}:
        try:
            asyncio.run(start(args.port, desktop=args.command == 'desktop'))
        except KeyboardInterrupt:
            print('\nkkbot 已停止。')


if __name__ == '__main__':
    main()
