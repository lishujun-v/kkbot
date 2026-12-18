import {appFrame} from './frame.js';

export const name = 'kkapps';
export const inject = ['navigation.ui'];

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function glyph(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.classList.add('ui-icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', '/assets/icons.svg#' + name);
  svg.append(use);
  return svg;
}

function readView(frame, snapshot) {
  if (!frame?.contentWindow) return snapshot;
  const {port1, port2} = new MessageChannel();
  return new Promise(resolve => {
    const finish = view => {
      clearTimeout(timeout);
      port1.close();
      resolve({...snapshot, view});
    };
    const timeout = setTimeout(() => finish(), 200);
    port1.onmessage = event => finish(typeof event.data === 'string' ? event.data.slice(0, 3200) : undefined);
    // The opaque sandbox requires '*'. Only an empty request and one reply port cross the boundary.
    try { frame.contentWindow.postMessage('kkapps.view.v1', '*', [port2]); }
    catch { finish(); }
  });
}

export function apply(ctx) {
  const navigation = ctx.get('navigation.ui');
  const panel = element('section', 'rail-page kkapps-page');
  panel.setAttribute('aria-label', '应用广场');
  const heading = element('header', 'rail-page-heading');
  const back = element('button', 'rail-page-action');
  back.type = 'button';
  back.append(glyph('arrow-left'), '应用广场');
  back.hidden = true;
  const refresh = element('button', 'rail-page-action');
  refresh.type = 'button';
  refresh.append(glyph('refresh-cw'), '刷新');
  const headerStart = element('div', 'kkapps-heading-start');
  headerStart.append(back);
  heading.append(headerStart, refresh);
  const content = element('div', 'kkapps-content');
  const status = element('p', 'kkapps-status');
  status.setAttribute('role', 'status');
  const tooltip = element('div', 'kkapps-app-tooltip');
  tooltip.hidden = true;
  tooltip.setAttribute('aria-hidden', 'true');
  headerStart.append(status);
  panel.append(heading, content, tooltip);

  const listeners = new AbortController();
  let request;
  let routeKey, snapshot;
  let tooltipTimer;

  function hideTooltip() {
    clearTimeout(tooltipTimer);
    tooltip.hidden = true;
  }

  function scheduleTooltipHide() {
    clearTimeout(tooltipTimer);
    tooltipTimer = setTimeout(hideTooltip, 150);
  }

  function appTile(app) {
    const link = element('a', 'kkapps-app-tile');
    link.href = '#kkapps/' + app.id;
    const metadata = [app.category, app.version].filter(Boolean).join(' · ');
    link.setAttribute('aria-description', [app.description, metadata].filter(Boolean).join('。'));
    const mark = element('span', 'kkapps-app-mark');
    mark.setAttribute('aria-hidden', 'true');
    const fallback = glyph('workbench');
    mark.append(fallback);
    if (app.icon_url) {
      const img = element('img');
      img.alt = '';
      img.onload = () => fallback.remove();
      img.onerror = () => img.remove();
      img.src = app.icon_url;
      mark.append(img);
    }
    link.append(mark, element('span', 'kkapps-app-name', app.name));

    function showTooltip() {
      clearTimeout(tooltipTimer);
      tooltip.replaceChildren(element('strong', '', app.name));
      if (app.description) tooltip.append(element('p', '', app.description));
      if (metadata) tooltip.append(element('small', '', metadata));
      tooltip.hidden = false;

      const icon = link.getBoundingClientRect();
      const bounds = panel.getBoundingClientRect();
      const body = content.getBoundingClientRect();
      const gap = 8;
      const below = icon.bottom + gap;
      const above = icon.top - gap;
      const spaceBelow = Math.min(body.bottom, window.innerHeight) - gap - below;
      const spaceAbove = above - Math.max(body.top, 0) - gap;
      tooltip.style.maxHeight = '';
      const placeBelow = tooltip.offsetHeight <= spaceBelow || spaceBelow >= spaceAbove;
      tooltip.style.maxHeight = Math.max(0, placeBelow ? spaceBelow : spaceAbove) + 'px';
      tooltip.scrollTop = 0;
      const width = tooltip.offsetWidth;
      const center = icon.left + icon.width / 2 - bounds.left;
      const left = Math.max(gap, Math.min(center - width / 2, bounds.width - width - gap));
      const top = placeBelow ? below : above - tooltip.offsetHeight;
      tooltip.style.left = left + 'px';
      tooltip.style.top = (top - bounds.top) + 'px';
    }

    link.addEventListener('pointerenter', event => {
      if (event.pointerType === 'mouse' || event.pointerType === 'pen') showTooltip();
    });
    link.addEventListener('pointerleave', () => {
      if (!link.matches(':focus-visible')) scheduleTooltipHide();
    });
    link.addEventListener('focus', () => {
      if (link.matches(':focus-visible')) showTooltip();
    });
    link.addEventListener('blur', hideTooltip);
    link.addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigation.open('kkapps', '/' + app.id);
    });
    return link;
  }

  function showCatalog(catalog) {
    if (catalog.apps.length) {
      const grid = element('div', 'kkapps-grid');
      grid.append(...catalog.apps.map(appTile));
      content.append(grid);
    } else {
      const empty = element('div', 'kkapps-empty');
      empty.append(glyph('workbench'), element('h2', '', '还没有应用'),
        element('p', '', '把应用目录放到 ~/.kkbot/apps，然后点击刷新。'));
      content.append(empty);
    }
    if (catalog.issues.length) {
      const details = element('details', 'kkapps-issues');
      details.append(element('summary', '', catalog.issues.length + ' 个应用目录需要检查'));
      const list = element('ul');
      for (const issue of catalog.issues) list.append(element('li', '', issue.directory + ' · ' + issue.message));
      details.append(list);
      content.append(details);
    }
  }

  async function route(force = false) {
    const [page, appID] = location.hash.slice(1).split('/');
    const key = page === 'kkapps' ? location.hash : null;
    if (!force && key === routeKey) return;
    routeKey = key;
    snapshot = undefined;
    request?.abort();
    hideTooltip();
    content.replaceChildren();
    status.textContent = '';
    if (!key) return;
    back.hidden = !appID;
    headerStart.replaceChildren(back, status);
    status.textContent = '正在读取应用…';
    const controller = new AbortController();
    request = controller;
    try {
      const response = await fetch('/api/kkapps', {signal: controller.signal});
      if (!response.ok) throw new Error('读取应用失败，请重试。');
      const catalog = await response.json();
      if (controller.signal.aborted) return;
      status.textContent = '';
      if (!appID) {
        snapshot = {apps: catalog.apps.slice(0, 50).map(({id, name, category}) => ({id, name, category}))};
        status.textContent = `共 ${catalog.apps.length} 个应用`;
        showCatalog(catalog);
        return;
      }
      const app = catalog.apps.find(item => item.id === appID);
      if (!app) {
        status.textContent = '这个应用不可用，请返回应用广场检查。';
        return;
      }
      const {id, name, description, category, version, entry_url} = app;
      snapshot = {app: {id, name, description, category, version, entry_url}};
      headerStart.append(element('h1', '', app.name));
      content.append(appFrame(app));
    } catch (error) {
      if (!controller.signal.aborted) status.textContent = '读取应用失败，请重试。';
    }
  }

  refresh.onclick = () => route(true);
  back.onclick = () => navigation.open('kkapps');
  const eventOptions = {signal: listeners.signal};
  tooltip.addEventListener('pointerenter', () => clearTimeout(tooltipTimer), eventOptions);
  tooltip.addEventListener('pointerleave', scheduleTooltipHide, eventOptions);
  content.addEventListener('scroll', hideTooltip, eventOptions);
  window.addEventListener('resize', hideTooltip, eventOptions);
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape') hideTooltip();
  }, eventOptions);
  window.addEventListener('hashchange', () => route(), eventOptions);
  ctx.onDispose(navigation.register({id: 'kkapps', panel, context: () => readView(content.querySelector('iframe'), snapshot)}));
  ctx.onDispose(() => { hideTooltip(); listeners.abort(); request?.abort(); });
  route();
}
