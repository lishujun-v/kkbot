"""Foreground POSIX shell execution for the task-scoped tool registry."""
import asyncio
import codecs
import os
import signal
import shlex
import shutil
import sys
from pathlib import Path

from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT, execution_mode
from .dependencies import dependency_hint, local_pip
from .git import macos_git

SHELLS = {'bash': '/bin/bash', 'sh': '/bin/sh', 'zsh': '/bin/zsh'}
RUNTIME = {'type': 'integer', 'minimum': 1, 'maximum': 86400}
OUTPUT = {'type': 'integer', 'minimum': 1000, 'maximum': 50000}
PARAMETERS = {'type': 'object', 'properties': {
    'command': {'type': 'string', 'minLength': 1}, 'cmd': {'type': 'string', 'minLength': 1},
    'working_dir': {'type': 'string'}, 'workdir': {'type': 'string'},
    'max_runtime': RUNTIME, 'timeout': RUNTIME, 'max_output_chars': OUTPUT,
    'max_output_tokens': OUTPUT, 'shell': {'enum': list(SHELLS)}, 'login': {'type': 'boolean'},
    'sandbox_permissions': {'enum': ['workspace', 'full_access']},
    'justification': {'type': 'string', 'maxLength': 500},
}, 'additionalProperties': False}

# macOS WebUI policy. Pass paths as profile parameters, never as profile source.
PROFILE = """
(version 1)
(deny default)
(allow process-fork process-exec process-info* sysctl-read mach-lookup)
(allow signal (target same-sandbox))
(allow network-outbound (remote tcp "*:80") (remote tcp "*:443")
                        (remote udp "*:53") (remote tcp "*:53")
                        (literal "/private/var/run/mDNSResponder"))
(allow file-read* (subpath "/private/etc/ssl") (literal "/private/etc/hosts")
                  (literal "/private/var/run/resolv.conf"))
; macOS resolves these system symlinks before accessing resolver configuration.
(allow file-read-metadata (literal "/etc") (literal "/var"))
(allow file-read* (literal "/") (subpath "/bin") (subpath "/usr/bin") (subpath "/usr/lib")
                  (subpath "/usr/libexec") (subpath "/usr/share") (subpath "/private/var/db/dyld")
                  (subpath "/dev") (literal "/private/var/select/sh")
                  (subpath "/System") (subpath (param "WORKSPACE")))
(allow file-read* (subpath (param "VENV")) (subpath (param "PYTHON_LIB"))
                  (literal (param "PYTHON_EXEC")) (literal (param "UV_EXEC")))
(allow file-write* (subpath (param "WORKSPACE")) (literal "/dev/null"))
(deny file-read* file-write* (subpath (param "SESSIONS")))
(deny file-write-unlink (literal (param "WORKSPACE")))
"""


async def _capture(reader, limit):
    decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
    parts = []
    remaining = limit
    truncated = False
    while True:
        chunk = await reader.read(8192)
        text = decoder.decode(chunk, final=not chunk)
        if remaining:
            parts.append(text[:remaining])
        truncated |= len(text) > remaining
        remaining -= min(remaining, len(text))
        if not chunk:
            break
    return ''.join(parts) + ('\n[output truncated]' if truncated else '')


def _alias(args, name, alias, default=None):
    if name in args and alias in args:
        raise ValueError(f'{name} and {alias} are mutually exclusive')
    return args.get(name, args.get(alias, default))


def _python_link_paths(python):
    """Keep the lexical paths in the interpreter's symlink chain for sandbox access."""
    paths = []
    current = python
    while current not in paths and current.is_symlink():
        paths.append(current)
        target = Path(os.readlink(current))
        current = Path(os.path.abspath(target if target.is_absolute() else current.parent / target))
    paths.append(current)
    return paths


def register_bash(registry, config):
    async def execute(**args):
        # Keep the lexical venv path: resolving its Python symlink would lose venv discovery.
        venv = Path(sys.prefix).absolute()
        with macos_git() as git, local_pip(venv) as pip_wrappers:
            return await run_command(args, git, venv, pip_wrappers)

    async def run_command(args, git, venv, pip_wrappers):
        command = _alias(args, 'command', 'cmd')
        if not command or not command.strip():
            raise ValueError('A non-empty command is required')
        timeout = _alias(args, 'max_runtime', 'timeout', config.bash_timeout)
        limit = _alias(args, 'max_output_chars', 'max_output_tokens', 10000)
        root = config.workdir.resolve()
        cwd = (root / _alias(args, 'working_dir', 'workdir', '.')).resolve(strict=True)
        if not cwd.is_dir():
            raise ValueError('working_dir must be an existing directory')
        unrestricted = not config.web_shell or execution_mode(config) in ('ask', 'auto')
        if not unrestricted:
            if args.get('sandbox_permissions') == 'full_access':
                raise ValueError('安全模式禁止请求工作区外的权限')
            if not cwd.is_relative_to(root):
                raise ValueError('安全模式仅允许在工作区内执行命令')
        shell = args.get('shell', 'bash')
        login = args.get('login', False)
        if login and shell == 'sh':
            raise ValueError('login requires bash or zsh')
        command_allowlist_applies = not config.web_shell or not unrestricted
        if command_allowlist_applies and config.allowed_commands is not None and command not in config.allowed_commands:
            raise ValueError('Command outside the configured command list')
        python_exec = Path(sys.executable).resolve()
        python_lib = Path(sys.base_prefix).resolve() / 'lib'
        uv_path = shutil.which('uv')
        uv_exec = Path(uv_path).resolve() if uv_path else python_exec
        env = dict(os.environ) if unrestricted else {key: os.environ[key] for key in ('LANG', 'TERM') if key in os.environ}
        cleaned = ('PYTHONHOME', 'PYTHONPATH', 'CONDA_PREFIX', 'CONDA_DEFAULT_ENV', 'UV_PROJECT', 'UV_PYTHON',
                   'UV_SYSTEM_PYTHON', 'PIP_USER', 'PIP_PREFIX', 'PIP_TARGET', 'PIP_ROOT')
        for key in cleaned:
            env.pop(key, None)
        old_path = env.get('PATH', '/usr/bin:/bin:/usr/sbin:/sbin')
        path_parts = [str(venv / 'bin')]
        if pip_wrappers:
            path_parts.append(str(pip_wrappers))
        git_wrapper, git_exec = git
        existing_git = shutil.which('git', path=old_path) if git_wrapper and unrestricted else None
        if git_wrapper and (not existing_git or Path(existing_git).resolve() == Path('/usr/bin/git')):
            path_parts.append(str(git_wrapper.parent))
        if uv_path:
            path_parts.append(str(Path(uv_path).absolute().parent))
        path_parts.append(old_path)
        fixed_env = {'PATH': os.pathsep.join(path_parts), 'VIRTUAL_ENV': str(venv),
                     'UV_PROJECT_ENVIRONMENT': str(venv), 'UV_NO_SYNC': '1',
                     'UV_PYTHON_DOWNLOADS': 'never', 'PIP_REQUIRE_VIRTUALENV': '1',
                     'UV_CACHE_DIR': str(root / '.kkbot-uv-cache'),
                     'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
        env.update(fixed_env)
        if not unrestricted:
            env.update(HOME=str(root), TMPDIR=str(root))
        # Never silently fall back to Apple's /usr/bin/python3 launcher when the
        # configured venv is missing or inaccessible inside the sandbox.
        python3 = venv / 'bin' / 'python3'
        preflight = (f'if [ ! -x {shlex.quote(str(python3))} ]; then '
                     "printf '%s\\n' 'kkbot Python 环境不可访问；请检查服务启动环境和沙箱配置。' >&2; exit 126; fi; ")
        # Login profiles can rewrite PATH; restore our environment after shell startup.
        if login:
            exports = '; '.join(f'export {key}={shlex.quote(value)}' for key, value in fixed_env.items())
            command = 'unset ' + ' '.join(cleaned) + '; ' + exports + '; ' + command
        command = preflight + command
        argv = [SHELLS[shell], '-lc' if login else '-c', command]
        if config.web_shell and not unrestricted:
            if not Path('/usr/bin/sandbox-exec').is_file():
                raise ValueError('安全沙箱不可用，命令未执行')
            links = _python_link_paths(python3)
            link_params = []
            for index, path in enumerate(links):
                link_params.extend(['-D', f'PYTHON_LINK_{index}={path}'])
            profile = PROFILE + '\n' + '\n'.join(
                f'(allow file-read* (literal (param "PYTHON_LINK_{index}")))' for index in range(len(links)))
            if pip_wrappers:
                link_params.extend(['-D', f'PIP_WRAPPERS={pip_wrappers}'])
                profile += '\n(allow file-read* (subpath (param "PIP_WRAPPERS")))'
            if git_wrapper:
                link_params.extend(['-D', f'GIT_WRAPPER_DIR={git_wrapper.parent}',
                                    '-D', f'GIT_WRAPPER={git_wrapper}'])
                profile += ('\n(allow file-read-metadata (literal (param "GIT_WRAPPER_DIR")))'
                            '\n(allow file-read* (literal (param "GIT_WRAPPER")))')
            if git_exec:
                git_usr = git_exec.parent.parent
                link_params.extend(['-D', f'GIT_EXEC={git_exec}',
                                    '-D', f'GIT_CORE={git_usr / "libexec/git-core"}',
                                    '-D', f'GIT_SHARE={git_usr / "share/git-core"}'])
                profile += ('\n(allow file-read* (literal (param "GIT_EXEC"))'
                            ' (subpath (param "GIT_CORE")) (subpath (param "GIT_SHARE")))')
                # Git canonicalizes the repository path one parent at a time.
                for index, parent in enumerate(root.parents):
                    name = f'WORKSPACE_PARENT_{index}'
                    link_params.extend(['-D', f'{name}={parent}'])
                    profile += f'\n(allow file-read-metadata (literal (param "{name}")))'
            argv = ['/usr/bin/sandbox-exec', '-D', f'WORKSPACE={root}', '-D',
                    f'SESSIONS={root / "sessions"}', '-D', f'VENV={venv}', '-D',
                    f'PYTHON_LIB={python_lib}', '-D', f'PYTHON_EXEC={python_exec}',
                    '-D', f'UV_EXEC={uv_exec}', *link_params, '-p', profile, *argv]
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, start_new_session=True, env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        capture = asyncio.gather(_capture(proc.stdout, limit), _capture(proc.stderr, limit), proc.wait())
        try:
            stdout, stderr, code = await asyncio.wait_for(asyncio.shield(capture), timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr, code = await capture
            if isinstance(exc, asyncio.CancelledError):
                raise
            return {'error': f'Bash timed out after {timeout:g} seconds', 'timed_out': True,
                    'stdout': stdout, 'stderr': stderr, 'exit_code': code}
        result = {'stdout': stdout, 'stderr': stderr, 'exit_code': code}
        if hint := dependency_hint(stdout, stderr, venv):
            result['hint'] = hint
        return result

    python = shlex.quote(str(Path(sys.prefix).absolute() / 'bin' / 'python3'))
    description = ('Execute a foreground shell command (command or cmd) in the workspace. '
                   'Python and uv use kkbot’s existing virtual environment. If a dependency is missing, '
                   'report it to the user without installing automatically. For a third-party Python '
                   f'package, resolve the package name and suggest uv pip install --python {python} <package>. '
                   'Use the active interpreter (python3 -m pip) to inspect pip, rather than bare pip3. '
                   'Never use global or user-site installs, sudo, brew install, or system developer-tool '
                   'installers to satisfy a missing dependency. For a native tool without a Python package, '
                   'report the missing executable and leave installation to the user. '
                   'For network diagnostics preserve errors and exit status: use curl -sS and avoid masking failures in pipelines (use set -o pipefail). '
                   f'Default execution timeout is {config.bash_timeout:g} seconds; set max_runtime for longer commands. '
                   'For multiple network requests use a per-request timeout and avoid making their combined time exceed max_runtime. '
                   'On timeout, inspect partial output and continue with a smaller or alternative operation when useful. '
                   'Optional working_dir, shell, login, max_runtime in seconds and max_output_chars per stream.')
    if config.web_shell:
        description += (' Authorization mode asks the user before every tool call. Approved commands and '
                        'automatic mode run with the kkbot process permissions. Safe mode confines '
                        'shell access to the workspace policy.')
        if not Path('/usr/bin/sandbox-exec').is_file():
            description += ' The safe-mode sandbox is unavailable on this host.'
    if config.allowed_commands is not None:
        scope = ' in safe mode' if config.web_shell else ''
        description += f' Exact permitted commands{scope}: ' + ', '.join(config.allowed_commands)
    return registry.register('bash', description, PARAMETERS, execute)


class BashToolPlugin(BuiltinPlugin):
    name = 'bash'
    inject = ('tool.registry', ENVIRONMENT)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        ctx.effect(register_bash(ctx.get('tool.registry'), config))
