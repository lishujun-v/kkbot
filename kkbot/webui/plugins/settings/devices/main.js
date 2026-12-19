import {deviceRow, permissionGroups, template} from './view.js';

export const name = 'settings-devices';
export const inject = ['settings.ui'];

const routeLabel = host => host === 'usb' ? 'USB · iPhone' : `Wi-Fi · ${host}`;
const availableHosts = state => state.usb ? ['usb', ...state.addresses] : state.addresses;
const staleHost = state => Boolean(state.host && (state.local_ready === false || !availableHosts(state).includes(state.host)));
const hasPairing = state => Boolean(state.qr || state.offer);

const actionErrors = {
  enable: '开启失败，请检查连接方式、局域网地址或端口占用后重试。',
  disable: '关闭失败，请重试。',
  invite: '生成二维码失败，请检查互联是否开启后重试。',
  approve: '配对失败，请检查配对是否过期，必要时重新生成二维码。',
  deny: '拒绝失败，请检查配对是否已过期。',
  revoke: '解除配对失败，请重试。',
};

async function deviceRequest(action, fields, signal) {
  const response = await fetch('/api/mobile/devices', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-KKBot-Devices': '1'},
    body: JSON.stringify({action, ...fields}),
    signal,
  });
  if (!response.ok) throw new Error('Device request failed');
  return response.json();
}

export function apply(ctx) {
  const panel = document.createElement('section');
  panel.className = 'device-settings';
  panel.innerHTML = template;
  const $ = selector => panel.querySelector(selector);
  const dialog = $('dialog');
  const body = $('.device-dialog-body');
  const host = $('[data-host]');
  const backup = $('[data-backup]');
  const views = Array.from(panel.querySelectorAll('[data-view]'));
  const fields = new Map();
  const rows = new Map();
  let state, view, selectedId, pendingConfirm, timer, poll, optionKey, offerKey, permissionKey;
  let lastHost, lastBackup;
  let active = false, busy = false;

  function notice(selector, message) {
    const element = $(selector);
    if (element.textContent !== message) element.textContent = message;
    element.hidden = !message;
  }

  function setStatus(element, label, kind) {
    element.textContent = label;
    element.dataset.kind = kind;
  }

  function updateRows() {
    const list = $('.device-list');
    for (const [id, row] of rows) {
      if (!state.devices.some(device => device.id === id)) {
        row.remove();
        rows.delete(id);
      }
    }
    for (const [index, device] of state.devices.entries()) {
      let row = rows.get(device.id);
      if (!row) {
        row = document.createElement('li');
        row.className = 'device-row';
        row.innerHTML = deviceRow;
        rows.set(device.id, row);
        row.querySelector('button').onclick = () => {
          selectedId = device.id;
          show('permissions');
        };
      }
      row.querySelector('[data-name]').textContent = device.name;
      setStatus(row.querySelector('[data-online]'), device.online ? '在线' : '离线', device.online ? 'on' : 'off');
      const when = device.seen ? new Date(device.seen * 1000).toLocaleString() : '暂无记录';
      row.querySelector('[data-seen]').textContent = '上次连接 · ' + when;
      const readStatus = row.querySelector('[data-read-status]');
      readStatus.hidden = !state.permissions?.includes('workspace_read');
      readStatus.textContent = '读取工作目录文件 · ' + (!device.workspace_read ? '未开启'
        : device.directory && device.files ? '已开启' : '还需开启浏览和传输权限');
      const button = row.querySelector('button');
      button.setAttribute('aria-label', '管理 ' + device.name + ' 的权限');
      button.disabled = busy;
      if (list.children[index] !== row) list.insertBefore(row, list.children[index] ?? null);
    }
    $('[data-count]').textContent = state.devices.length + ' 台设备';
    $('[data-empty]').hidden = state.devices.length > 0;
    $('[data-empty-help]').textContent = state.host && !staleHost(state)
      ? '点击「添加设备」生成手机配对二维码。' : '完成配对后，手机会出现在这里。';
  }

  function render() {
    if (!state) return;
    const enabled = Boolean(state.host);
    const stale = staleHost(state);
    const usable = availableHosts(state).length > 0;
    setStatus($('[data-status]'), stale ? '需要重新连接' : enabled ? '已开启' : '已关闭', stale ? 'warning' : enabled ? 'on' : 'off');
    $('[data-summary]').textContent = enabled
      ? (stale ? '恢复连接后，即可扫码添加设备。' : '使用 KKBot 手机端扫码，即可在手机上发起任务。')
      : usable ? '先选择连接方式并开启互联，再用手机扫码。'
        : '未找到可用的连接方式，请连接可信 Wi-Fi 或检查 USB 支持。';
    $('[data-primary]').hidden = stale;
    $('[data-primary]').disabled = busy || (!enabled && !usable);
    $('[data-primary] span').textContent = enabled ? (hasPairing(state) ? '继续配对' : '添加设备') : '开启互联';
    $('[data-connection-foot]').hidden = !enabled;
    $('[data-configure]').disabled = busy;
    $('[data-route]').textContent = enabled
      ? routeLabel(state.host) + (state.host === 'usb' && state.fallback ? ' · 已设备用 Wi-Fi' : '') : '';
    notice('[data-network-warning]', stale
      ? '本地连接不可用。请在「连接设置」查看远程状态，或关闭互联后重新选择本地连接方式。' : '');
    $('.device-list-section').hidden = false;
    updateRows();
    if (dialog.open) renderDialog();
  }

  function renderConnection() {
    const enabled = Boolean(state.host);
    $('[data-connected]').hidden = !enabled;
    $('[data-enable-form]').hidden = enabled;
    $('[data-disable]').disabled = busy;
    if (enabled) {
      lastHost = state.host;
      lastBackup = state.host === 'usb' ? state.fallback : '';
      optionKey = null;
      $('[data-active-route]').textContent = routeLabel(state.host);
      notice('[data-active-backup]', state.host === 'usb'
        ? `备用 Wi-Fi · ${state.fallback || '未启用'}` : '');
      notice('[data-remote]', state.remote ? '远程互联 · ' + state.remote : '');
      return;
    }

    const hosts = availableHosts(state);
    const nextKey = JSON.stringify(hosts);
    if (nextKey !== optionKey) {
      const previousHost = lastHost ?? host.value;
      const previousBackup = lastBackup ?? backup.value;
      lastHost = lastBackup = null;
      host.replaceChildren(...hosts.map(value => new Option(routeLabel(value), value)));
      if (hosts.includes(previousHost)) host.value = previousHost;
      else if (!hosts.length) host.add(new Option('无可用连接方式', ''));
      else if (previousHost) {
        host.add(new Option('原连接方式已失效，请重新选择', ''));
        host.value = '';
      }
      backup.replaceChildren(new Option('仅使用 USB', ''), ...state.addresses.map(ip => new Option(ip, ip)));
      if (state.addresses.includes(previousBackup)) backup.value = previousBackup;
      optionKey = nextKey;
    }
    const usb = host.value === 'usb';
    $('[data-backup-row]').hidden = $('[data-backup-help]').hidden = !usb;
    $('[data-host-help]').textContent = usb
      ? '用 USB 数据线连接 iPhone 和 Mac。' : '让手机和电脑连接同一个可信 Wi-Fi，并允许设备互访。';
    host.disabled = busy || !hosts.length;
    backup.disabled = busy;
    $('[data-enable]').disabled = busy || !host.value;
  }

  function renderPair() {
    const valid = state.host && !staleHost(state);
    const offer = valid ? state.offer : null;
    const qr = valid ? state.qr : null;
    const image = $('[data-scan] img');
    if (offer?.ticket !== offerKey) {
      $('[data-stop]').checked = true;
      offerKey = offer?.ticket;
    }
    $('[data-scan]').hidden = Boolean(offer);
    $('[data-offer]').hidden = !offer;
    image.hidden = !qr;
    if (qr && image.getAttribute('src') !== qr) image.src = qr;
    if (!qr) image.removeAttribute('src');
    $('[data-scan-title]').textContent = qr ? '打开 KKBot 手机端扫码' : busy ? '正在生成配对二维码…'
      : valid ? '当前没有有效二维码' : '设备互联不可用';
    $('[data-scan-help]').textContent = valid
      ? (state.host === 'usb'
        ? (state.usb_status || '扫码时请保持 USB 数据线连接。')
        : '请保持手机和电脑连接同一个可互访的 Wi-Fi。')
      : '请返回「连接设置」，检查互联状态。';
    if (qr) $('[data-scan-help]').textContent += ' iPhone 版需 iOS 26 或更高版本。';
    notice('[data-scan-time]', qr ? `二维码剩余 ${state.ttl} 秒` : '');
    if (offer) {
      $('[data-pair-name]').textContent = offer.name;
      $('[data-code]').textContent = offer.code;
      notice('[data-offer-time]', `核对有效期剩余 ${state.ttl} 秒`);
    }
    $('[data-invite]').hidden = !valid || Boolean(offer);
    $('[data-invite]').textContent = qr ? '重新生成' : '生成二维码';
    $('[data-invite]').disabled = busy;
    for (const key of ['deny', 'approve']) {
      const button = $(`[data-${key}]`);
      button.hidden = !offer;
      button.disabled = busy;
    }
    $('[data-stop]').disabled = busy;
  }

  function buildPermissions() {
    const key = JSON.stringify(state.permissions ?? null);
    if (permissionKey === key) return;
    permissionKey = key;
    const root = $('[data-permissions]');
    root.replaceChildren();
    fields.clear();
    for (const [group, permissions] of permissionGroups) {
      const supported = permissions.filter(([field]) => !state.permissions || state.permissions.includes(field));
      if (!supported.length) continue;
      const fieldset = document.createElement('fieldset');
      const legend = document.createElement('legend');
      legend.textContent = group;
      fieldset.append(legend);
      for (const [field, title, description] of supported) {
        const label = document.createElement('label');
        const copy = document.createElement('span');
        const heading = document.createElement('strong');
        heading.id = 'device-permission-' + field;
        heading.textContent = title;
        const note = document.createElement('small');
        note.id = heading.id + '-note';
        note.textContent = description;
        copy.append(heading, note);
        const toggle = document.createElement('input');
        toggle.type = 'checkbox';
        toggle.setAttribute('role', 'switch');
        toggle.setAttribute('aria-labelledby', heading.id);
        toggle.setAttribute('aria-describedby', note.id);
        toggle.onchange = () => {
          const enabled = toggle.checked;
          toggle.checked = !enabled;
          if (enabled) {
            confirm({title, text: description + ' 授权后手机会自动重连。', action: 'set_' + field,
              fields: {id: selectedId, enabled}, button: '允许', trigger: toggle});
          } else {
            mutate('set_' + field, {id: selectedId, enabled});
          }
        };
        label.append(copy, toggle);
        fieldset.append(label);
        fields.set(field, toggle);
      }
      root.append(fieldset);
    }
  }

  function renderDialog() {
    $('.device-close').disabled = busy;
    if (view === 'connection') renderConnection();
    if (view === 'pair') renderPair();
    if (view !== 'permissions' && view !== 'confirm') return;
    const device = state.devices.find(item => item.id === selectedId);
    if (!device) {
      dialog.close();
      return;
    }
    if (view === 'confirm') {
      $('[data-confirm-name]').textContent = device.name;
      $('[data-confirm]').disabled = $('[data-back]').disabled = busy;
      return;
    }
    buildPermissions();
    let allowed = 0;
    for (const [key, toggle] of fields) {
      toggle.checked = Boolean(device[key]);
      toggle.disabled = busy;
      if (toggle.checked) allowed++;
    }
    $('[data-device-meta]').textContent = `${device.name} · ${device.id.slice(0, 8)}`;
    $('[data-device-rights]').textContent = `基础权限 · 对话${device.stop ? '、停止自己的任务' : ''}　/　已授权 ${allowed} 项`;
    $('[data-revoke]').disabled = busy;
  }

  function show(next, title) {
    view = next;
    notice('[data-error]', '');
    $('#device-dialog-title').textContent = title ?? {
      connection: state.host ? '连接设置' : '开启设备互联',
      pair: '添加设备',
      permissions: '设备权限',
    }[next];
    for (const section of views) section.hidden = section.dataset.view !== next;
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
    renderDialog();
    $('.device-close').focus();
    schedule();
  }

  function confirm(options) {
    pendingConfirm = options;
    show('confirm', options.title);
    $('[data-confirm-text]').textContent = options.text;
    $('[data-confirm]').textContent = options.button;
    $('[data-confirm]').className = options.action === 'revoke' ? 'settings-secondary device-danger' : 'settings-save';
    $('[data-back]').focus();
  }

  function backToPermissions() {
    const trigger = pendingConfirm?.trigger;
    pendingConfirm = null;
    show('permissions');
    trigger?.focus();
  }

  function stopPoll() {
    clearTimeout(timer);
    poll?.abort();
    poll = null;
  }

  function schedule() {
    clearTimeout(timer);
    if (!active || busy || poll) return;
    const pairing = dialog.open && view === 'pair' && state && hasPairing(state);
    timer = setTimeout(refresh, pairing ? 1000 : 4000);
  }

  async function refresh() {
    if (!active || busy || poll) return;
    const request = new AbortController();
    poll = request;
    try {
      const result = await deviceRequest('status', {}, request.signal);
      if (poll !== request) return;
      state = result;
      notice('[data-status-error]', '');
      render();
    } catch {
      if (poll === request) notice('[data-status-error]', '暂时无法读取设备状态，稍后会自动重试。');
    } finally {
      if (poll === request) {
        poll = null;
        schedule();
      }
    }
  }

  async function mutate(action, payload = {}) {
    if (!active || busy) return;
    stopPoll();
    busy = true;
    const focused = document.activeElement;
    notice('[data-error]', '');
    notice('[data-feedback]', '');
    render();
    let succeeded = false;
    try {
      state = await deviceRequest(action, payload);
      succeeded = true;
      notice('[data-status-error]', '');
    } catch {
      if (active) notice('[data-error]', actionErrors[action] || '权限修改失败，请重试。');
    } finally {
      busy = false;
      if (active) {
        if (succeeded) afterAction(action);
        render();
        if (dialog.open && focused?.isConnected && !focused.closest('[hidden]')) focused.focus();
        schedule();
      }
    }
  }

  function afterAction(action) {
    if (action === 'disable' && dialog.open) show('connection');
    if (action.startsWith('set_') && dialog.open && view === 'confirm') backToPermissions();
    const message = {
      enable: '互联已开启，可以添加设备。', approve: '设备已配对。',
      deny: '已拒绝这次配对请求。', revoke: '设备已解除配对。',
    }[action];
    if (message) {
      dialog.close();
      notice('[data-feedback]', message);
    }
  }

  $('[data-primary]').onclick = () => {
    if (!state.host) show('connection');
    else {
      show('pair');
      if (!hasPairing(state)) mutate('invite');
    }
  };
  $('[data-configure]').onclick = () => show('connection');
  host.onchange = renderConnection;
  $('[data-enable-form]').onsubmit = event => {
    event.preventDefault();
    if (host.value) mutate('enable', {host: host.value, fallback: host.value === 'usb' ? backup.value : null});
  };
  $('[data-disable]').onclick = () => mutate('disable');
  $('[data-invite]').onclick = () => mutate('invite');
  for (const action of ['approve', 'deny']) {
    $(`[data-${action}]`).onclick = () => {
      if (state.offer) mutate(action, {ticket: state.offer.ticket, stop: $('[data-stop]').checked});
    };
  }
  $('[data-revoke]').onclick = () => confirm({
    title: '解除配对', text: '解除后，这台手机将无法连接，重新使用时需要扫码配对。',
    action: 'revoke', fields: {id: selectedId}, button: '解除配对', trigger: $('[data-revoke]'),
  });
  $('[data-confirm]').onclick = () => mutate(pendingConfirm.action, pendingConfirm.fields);
  $('[data-back]').onclick = backToPermissions;
  $('.device-close').onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => {
    if (busy || view === 'confirm') {
      event.preventDefault();
      if (!busy) backToPermissions();
    }
  });
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    $('[data-scan] img').removeAttribute('src');
    if (!panel.contains(document.activeElement) && active) {
      const target = $('[data-primary]').hidden ? $('[data-configure]') : $('[data-primary]');
      target.focus();
    }
    schedule();
  });

  function close() {
    active = false;
    stopPoll();
    dialog.close();
  }
  const unregister = ctx.get('settings.ui').register({
    id: 'devices', label: '设备互联', panel,
    onOpen: () => { active = true; refresh(); },
    onClose: close,
  });
  ctx.onDispose(() => { close(); unregister(); });
}
