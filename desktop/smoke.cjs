// Run against the packaged executable. Use a temporary home and no model keys.
const { _electron } = require('playwright-core')
const { mkdtempSync, rmSync, existsSync } = require('node:fs')
const { join, resolve } = require('node:path')
const { tmpdir } = require('node:os')
const assert = require('node:assert/strict')
const { execFile } = require('node:child_process')
const { promisify } = require('node:util')

async function smoke() {
  const home = mkdtempSync(join(tmpdir(), 'kkbot 测试 '))
  const executablePath = resolve(process.argv[2])
  const args = ['--user-data-dir=' + join(home, 'profile')]
  const env = { ...process.env, HOME: home, USERPROFILE: home }
  let app
  try {
    app = await _electron.launch({ executablePath, args, env, timeout: 25000 })
    const page = await app.firstWindow({ timeout: 20000 })
    page.setDefaultTimeout(10000)
    const errors = []
    page.on('pageerror', err => errors.push(err.message))
    await page.waitForSelector('#prompt')
    const url = page.url()
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/$/)
    assert.ok(existsSync(join(home, '.kkbot')))
    assert.equal((await fetch(url+'api/sessions')).status, 401)
    assert.equal(await page.evaluate(async () => (await fetch('/api/sessions')).status), 200)
    assert.equal(await page.evaluate(() => typeof window.require), 'undefined')
    assert.equal(await page.evaluate(() => new Promise(resolve => {
      const ws = new WebSocket(location.origin.replace('http:', 'ws:')+'/api/ws')
      ws.onopen = () => { resolve(true); ws.close() }
      ws.onerror = () => resolve(false)
    })), true)
    for (const key of ['materials', 'creation', 'schedules', 'discussion', 'kkapps']) {
      await page.locator('.rail-link[href="#' + key + '"]').click()
      await page.locator('.navigation-page:not([hidden]):not([role=status])').first().waitFor()
    }
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close())
    assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible()), false)
    await promisify(execFile)(executablePath, args, { env, timeout: 10000 })
    assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible()), true)
    assert.deepEqual(errors, [])
    await app.close()
    app = null
    await assert.rejects(fetch(url))
    console.log('Electron smoke passed')
  } finally {
    if (app) await app.close()
    rmSync(home, { recursive: true, force: true })
  }
}

smoke().catch(error => { console.error(error); process.exitCode = 1 })
