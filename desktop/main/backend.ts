import { spawn } from 'node:child_process'
import { join } from 'node:path'
import { createInterface } from 'node:readline'

export interface Connection { url: string; session: string }

export function startBackend(runtime: string, cwd: string, onExit: (message: string) => void) {
  const child = spawn(join(runtime, 'bin/python3'), ['-I', '-B', '-u', '-m', 'kkbot.cli', 'desktop'],
    { cwd, stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true })
  const lines = createInterface({ input: child.stdout })
  let stopping = false
  let running = false
  const closed = new Promise<void>(resolve => child.once('close', () => resolve()))
  const ready = new Promise<Connection>((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('本地服务启动超时')), 60000)
    child.once('error', error => { clearTimeout(timeout); reject(error) })
    child.once('close', code => {
      clearTimeout(timeout)
      const message = '本地服务已停止（' + code + '）'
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
