import { app, BrowserWindow, dialog, Menu, nativeImage, session, shell, Tray } from 'electron'
import { join } from 'node:path'
import { startBackend, type Connection } from './backend'

let window: BrowserWindow | undefined
let tray: Tray | undefined
let backend: ReturnType<typeof startBackend> | undefined
let quitting = false

function show() {
  if (!window || window.isDestroyed()) return
  if (window.isMinimized()) window.restore()
  window.show()
  window.focus()
}

function fail(message: string) {
  if (quitting) return
  dialog.showErrorBox('KKBot 启动或运行失败', message)
  app.quit()
}

async function openWindow({ url, session: credential }: Connection, icon: string) {
  const profile = session.fromPartition('kkbot')
  profile.setPermissionRequestHandler((_wc, _name, reply) => reply(false))
  profile.setPermissionCheckHandler(() => false)
  const port = new URL(url).port
  // HTTP cookies alone cannot isolate ports. Restrict the credential to this instance.
  profile.webRequest.onBeforeSendHeaders((details, reply) => {
    const request = new URL(details.url)
    if ((request.origin === url || request.origin === url.replace('http:', 'ws:')) &&
        request.pathname.startsWith('/api/')) {
      details.requestHeaders.Cookie = 'kkbot_' + port + '=' + credential
    }
    reply({ requestHeaders: details.requestHeaders })
  })
  const win = new BrowserWindow({
    width: 1360, height: 880, minWidth: 800, minHeight: 560, show: false, icon,
    webPreferences: { session: profile, nodeIntegration: false, contextIsolation: true, sandbox: true }
  })
  window = win
  win.on('close', event => {
    if (!quitting && tray) { event.preventDefault(); win.hide() }
  })
  win.webContents.on('will-navigate', (event, target) => {
    if (new URL(target).origin !== url) event.preventDefault()
  })
  win.webContents.setWindowOpenHandler(({ url: target }) => {
    const link = new URL(target)
    if (link.origin === url) {
      return { action: 'allow', overrideBrowserWindowOptions: {
        webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, session: profile }
      } }
    }
    if (['https:', 'http:'].includes(link.protocol)) void shell.openExternal(target)
    return { action: 'deny' }
  })
  await win.loadURL(url)
  if (!quitting) show()
}

async function start() {
  const resources = app.isPackaged ? process.resourcesPath : join(__dirname, '../..')
  const icon = join(resources, app.isPackaged ? 'logo.png' : 'site/logo.png')
  const runtime = join(resources, app.isPackaged ? 'runtime' : 'build/electron-runtime')
  tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 18, height: 18 }))
  tray.setToolTip('KKBot')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: '打开 KKBot', click: show },
    { label: '退出 KKBot', click: () => app.quit() }
  ]))
  tray.on('click', show)
  backend = startBackend(runtime, app.getPath('home'), fail)
  const connection = await backend.ready
  if (!quitting) await openWindow(connection, icon)
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', show)
  app.on('activate', show)
  app.on('before-quit', event => {
    if (!backend || quitting) return
    event.preventDefault()
    quitting = true
    void backend.stop().finally(() => app.quit())
  })
  void app.whenReady().then(start).catch(error => fail(String(error)))
}
