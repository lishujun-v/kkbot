import {element, endpoint, iconButton} from './dom.js';

const lightTheme = {background: '#00000000', foreground: '#242424', cursor: '#363636', selectionBackground: '#00000024'};
const darkTheme = {background: '#00000000', foreground: '#ebebeb', cursor: '#e4e4e4', selectionBackground: '#ffffff30'};
const theme = () => document.documentElement.dataset.theme === 'dark' ? darkTheme : lightTheme;

export function terminalPane() {
  const pane = element('section', 'workbench-pane workbench-terminal-pane');
  const bar = element('div', 'workbench-bar');
  const title = element('strong', 'workbench-path', 'Bash');
  const connectionStatus = element('span', 'workbench-connection');
  connectionStatus.setAttribute('role', 'status');
  const stop = iconButton('结束终端', 'square');
  stop.hidden = true;
  bar.append(title, connectionStatus, stop);
  const welcome = element('div', 'workbench-start');
  const notice = element('p', 'workbench-note', '终端从当前工作目录启动，命令以运行 kkbot 的本机账户执行。');
  const start = element('button', 'workbench-start-button', '启动终端');
  start.type = 'button';
  welcome.append(notice, start);
  const surface = element('div', 'workbench-terminal');
  surface.hidden = true;
  pane.append(bar, welcome, surface);

  let workdir = '', generation = 0, socket, emulator, fit, started = false, starting = false, connected = false;
  let exitStatus = '';
  function update() {
    start.disabled = starting;
    start.textContent = starting ? '正在连接…' : '启动终端';
    stop.hidden = !started;
    stop.title = exitStatus ? '关闭终端记录' : '结束终端';
    stop.setAttribute('aria-label', stop.title);
    welcome.hidden = Boolean(emulator);
    surface.hidden = !emulator;
    connectionStatus.textContent = connected ? '已连接' : starting ? '正在连接' : exitStatus;
  }

  function shutdown() {
    generation++;
    const previous = socket;
    socket = null;
    connected = starting = started = false;
    previous?.close();
    emulator?.dispose();
    emulator = fit = null;
    surface.replaceChildren();
    exitStatus = '';
    update();
  }

  function measure() {
    if (!fit || !surface.getClientRects().length) return;
    const size = fit.proposeDimensions();
    if (!size) return;
    const cols = Math.min(400, Math.max(2, size.cols));
    const rows = Math.min(200, Math.max(2, size.rows));
    if (cols !== emulator.cols || rows !== emulator.rows) emulator.resize(cols, rows);
  }

  function send(value) {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(value));
  }

  async function connect() {
    if (starting || started) return;
    const attempt = ++generation;
    starting = true;
    exitStatus = '';
    update();
    try {
      const [{Terminal}, {FitAddon}] = await Promise.all([
        import('/vendor/xterm/xterm.mjs'), import('/vendor/xterm/addon-fit.mjs'),
      ]);
      if (attempt !== generation) return;
      emulator = new Terminal({theme: theme(), allowTransparency: true, fontSize: 12, scrollback: 3000,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
        cursorBlink: true, linkHandler: {activate() {}}});
      fit = new FitAddon();
      emulator.loadAddon(fit);
      started = true;
      update();
      emulator.open(surface);
      emulator.textarea?.setAttribute('aria-label', 'Bash 终端输入');
      measure();
      if (surface.getClientRects().length) emulator.focus();

      const address = new URL(endpoint('terminal', workdir, {cols: emulator.cols, rows: emulator.rows}), location.href);
      address.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = (socket = new WebSocket(address));
      ws.binaryType = 'arraybuffer';
      ws.onmessage = event => {
        if (ws !== socket) return;
        if (event.data instanceof ArrayBuffer) {
          emulator.write(new Uint8Array(event.data), () => { if (ws === socket) send({type: 'ack'}); });
          return;
        }
        const message = JSON.parse(event.data);
        if (message.type === 'ready') {
          connected = true;
          starting = false;
          measure();
          send({type: 'resize', cols: emulator.cols, rows: emulator.rows});
          update();
        } else if (message.type === 'exit' || message.type === 'error') {
          exitStatus = message.type === 'exit' ? '终端已退出'+(message.code == null ? '' : '（'+message.code+'）') : message.message;
        }
      };
      ws.onclose = () => {
        if (ws !== socket) return;
        socket = null;
        const wasConnected = connected;
        starting = connected = false;
        const text = exitStatus || (wasConnected ? '终端连接已断开' : '无法启动终端，请检查工作目录和服务状态');
        exitStatus = text;
        emulator.write('\r\n['+text+']\r\n');
        update();
      };
      emulator.onData(data => {
        if (!connected) return;
        if (data.length > 32768 || ws.bufferedAmount > 131072) {
          emulator.write('\r\n[输入过长或连接繁忙，请分段粘贴]\r\n');
          return;
        }
        for (const chunk of data.match(/[\s\S]{1,8192}/gu) || []) send({type: 'input', data: chunk});
      });
      emulator.onResize(({cols, rows}) => {
        if (connected) send({type: 'resize', cols, rows});
      });
    } catch {
      if (attempt !== generation) return;
      shutdown();
      exitStatus = '无法启动终端，请重试。';
      update();
    }
  }

  start.onclick = connect;
  stop.onclick = () => {
    shutdown();
    start.focus();
  };
  const sizeObserver = new ResizeObserver(measure);
  sizeObserver.observe(surface);
  const themeObserver = new MutationObserver(() => { if (emulator) emulator.options.theme = theme(); });
  themeObserver.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
  window.addEventListener('pagehide', shutdown);
  update();

  return {pane, measure, beforeClose: () => !(starting || connected) || confirm('关闭标签页将结束当前终端连接，确定关闭吗？'), setWorkdir(value) {
    if (value === workdir) return;
    workdir = value;
    shutdown();
  }, dispose() {
    window.removeEventListener('pagehide', shutdown);
    sizeObserver.disconnect();
    themeObserver.disconnect();
    shutdown();
  }};
}
