import { spawn } from 'node:child_process'
import { join } from 'node:path'
import { createInterface } from 'node:readline'

export interface Connection { url: string; session: string }

export function startBackend(runtime: string, cwd: string, onExit: (message: string) => void) {
  const args = ['-I', '-B', '-u', '-m', 'kkbot.cli', 'desktop']
  const windows = process.platform === 'win32'
  const env = { ...process.env }
  let exe = join(runtime, 'bin/python3')
  if (windows) {
    exe = join(env.SystemRoot || 'C:\\Windows', 'System32', 'wsl.exe')
    env.KKBOT_BUNDLE = join(runtime, '..', 'backend.tar.gz')
    env.WSLENV = ['KKBOT_BUNDLE/p', env.WSLENV].filter(Boolean).join(':')
    // Pass the Windows path via WSLENV, never interpolate it into shell code.
    const bootstrap = `set -eu
      umask 077
      test "$(id -u)" != 0
      cd "$HOME"
      base="$HOME/.cache/kkbot-desktop"
      mkdir -p "$base"
      digest=$(sha256sum < "$KKBOT_BUNDLE")
      dir="$base/\${digest%% *}"
      if [ ! -x "$dir/bin/python3" ]; then
        tmp=$(mktemp -d "$base/stage.XXXXXXXX")
        trap 'rm -rf "$tmp"' EXIT
        tar -xzf "$KKBOT_BUNDLE" -C "$tmp"
        mv -T "$tmp" "$dir"
        trap - EXIT
      fi
      exec "$dir/bin/python3" "$@"`
    args.unshift('-d', 'Ubuntu', '--exec', '/bin/sh', '-c', bootstrap, 'kkbot')
  }
  const child = spawn(exe, args, { cwd, env, stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true })
  const lines = createInterface({ input: child.stdout })
  let stopping = false
  let running = false
  const closed = new Promise<void>(resolve => child.once('close', () => resolve()))
  const ready = new Promise<Connection>((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('本地服务启动超时')), 60000)
    child.once('error', error => { clearTimeout(timeout); reject(error) })
    child.once('close', code => {
      clearTimeout(timeout)
      const message = windows && !running ? '请确认已安装 WSL 2 和 Ubuntu，并已创建普通用户。' : '本地服务已停止（' + code + '）'
      if (!running) reject(new Error(message))
      else if (!stopping) onExit(message)
    })
    lines.on('line', line => {
      if (running || !line.startsWith('KKBOT_READY ')) return
      clearTimeout(timeout)
      try {
        const data = JSON.parse(line.slice('KKBOT_READY '.length))
        if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(data.url) ||
            !/^[\w-]{43}$/.test(data.session)) throw new Error()
        running = true
        resolve(data)
      } catch { reject(new Error('本地服务启动信息无效')) }
    })
  })
  async function stop() {
    stopping = true
    child.stdin.end()
    const timer = setTimeout(() => child.kill('SIGKILL'), 10000)
    await closed
    clearTimeout(timer)
  }
  return { ready, stop }
}
