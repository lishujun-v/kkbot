import {createDock} from './dock.js';
import {setupSidebar} from './resizer.js';

export const name = 'navigation';
export const inject = ['dom'];

export function apply(ctx) {
  const $ = ctx.get('dom').byId;
  const workspace = $('conversation').parentElement;
  const list = $('nav-destinations');
  const entries = new Map();
  const listeners = new AbortController();
  const sidebar = setupSidebar($);
  const dock = createDock(workspace);
  const routes = new Set();
  let active;

  function pageContext(path) {
    const entry = entries.get(active);
    if (!entry?.context || entry.loading) return;
    const page = active;
    function capture({files, resource, ...data} = {}) {
      const snapshot = JSON.stringify(data);
      const excerpt = snapshot.slice(0, 12000).replace(/[\uD800-\uDBFF]$/, '');
      return {page, files, resource, snapshot: excerpt, truncated: snapshot.length > excerpt.length};
    }
    const state = entry.context(path);
    return state?.then ? state.then(capture) : capture(state);
  }

  function routeId() {
    const id = location.hash.slice(1).split('/', 1)[0];
    return entries.has(id) ? id : 'home';
  }

  function renderRoute() {
    const next = routeId();
    const changed = active !== next;
    if (changed) entries.get(active)?.leave?.();
    active = next;
    const entry = entries.get(active);
    dock.show(entry?.panel ? entry : null);
    for (const [id, entry] of entries) {
      const current = id === active;
      if (current) entry.link.setAttribute('aria-current', 'page');
      else entry.link.removeAttribute('aria-current');
      if (entry.panel) entry.panel.hidden = !current;
    }
    if (changed) entries.get(active)?.enter?.();
    for (const listener of routes) listener();
  }

  function open(id, detail = '') {
    const url = id === 'home' ? location.pathname + location.search : '#' + id + detail;
    if (id === 'home' ? location.hash : location.hash !== url) {
      history.pushState(null, '', url);
      window.dispatchEvent(new Event('hashchange'));
    }
    sidebar.closeDrawer();
  }

  function register({id, label, icon, panel, order = 100, withChat = false, ...hooks}) {
    const {enter, leave} = hooks;
    const slot = entries.get(id);
    if (slot?.loading) {
      slot.panel.replaceWith(panel);
      panel.classList.add('navigation-page');
      panel.tabIndex = -1;
      panel.hidden = active !== id;
      Object.assign(slot, hooks, {panel, loading: false, deferred: false});
      if (!panel.hidden) {
        renderRoute();
        enter?.();
        if (document.activeElement === slot.link) panel.focus({preventScroll: true});
      }
      return () => { if (active === id) leave?.(); panel.remove(); };
    }
    if (entries.has(id)) throw new Error('Duplicate navigation destination: ' + id);
    const link = document.createElement('a');
    link.className = 'rail-link';
    link.href = id === 'home' ? './' : '#' + id;
    const glyph = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    glyph.classList.add('ui-icon');
    glyph.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(glyph.namespaceURI, 'use');
    use.setAttribute('href', '/assets/icons.svg#' + icon);
    glyph.append(use);
    const caption = document.createElement('span');
    caption.textContent = label;
    link.append(glyph, caption);
    link.onclick = event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (withChat && active === id) { dock.reveal(); enter?.(); }
      else open(id);
      entries.get(id)?.panel?.focus({preventScroll: true});
    };
    const successor = [...list.children].find(item => Number(item.dataset.order) > order);
    link.dataset.order = order;
    list.insertBefore(link, successor ?? null);
    if (panel) {
      panel.classList.add('navigation-page');
      panel.tabIndex = -1;
      dock.container.append(panel);
    }
    entries.set(id, {link, panel, withChat, ...hooks});
    renderRoute();
    return () => {
      if (active === id) open('home');
      link.remove();
      panel?.remove();
      entries.delete(id);
    };
  }

  function defer({id, css, ...route}, load) {
    const panel = document.createElement('section');
    panel.setAttribute('role', 'status');
    const style = css && document.createElement('link');
    let disposed = false, dispose;
    async function enter() {
      const slot = entries.get(id);
      if (slot.loading || disposed) return;
      slot.loading = true;
      panel.textContent = '正在加载…';
      try {
        if (style && !style.sheet) {
          await new Promise((resolve, reject) => {
            style.rel = 'stylesheet';
            style.href = css;
            style.onload = resolve;
            style.onerror = reject;
            document.querySelector('link[href="/appearance.css"]').before(style);
          });
        }
        if (disposed) return;
        dispose = await load();
        if (disposed) await dispose();
      } catch (error) {
        slot.loading = false;
        style?.remove();
        console.error('Page load failed', id, error);
        const retry = document.createElement('button');
        retry.textContent = '加载失败，点击重试';
        retry.onclick = enter;
        panel.replaceChildren(retry);
      }
    }
    const unregister = register({id, ...route, panel, enter, deferred: true});
    ctx.onDispose(async () => {
      disposed = true;
      await dispose?.();
      style?.remove();
      unregister();
    });
  }

  window.addEventListener('hashchange', renderRoute, {signal: listeners.signal});
  document.addEventListener('click', event => {
    if (active !== 'home' && event.target.closest('#new-chat, #chat-history')) {
      dock.setChat(true);
      return sidebar.closeDrawer();
    }
    if (event.target.closest('#new-chat, #chat-history .history-item, [data-open-chat]')) open('home');
  }, {capture: true, signal: listeners.signal});
  ctx.onDispose(register({id: 'home', label: '首页', icon: 'house', order: 0}));
  ctx.onDispose(() => { listeners.abort(); sidebar.dispose(); dock.dispose(); });
  function badge(id, count, message = '待处理', level = 'action') {
    const link = entries.get(id)?.link;
    if (!link) return;
    link.classList.toggle('has-rail-badge', count > 0);
    if (count > 0) {
      link.dataset.badge = level;
      link.dataset.count = count > 9 ? '9+' : String(count);
      link.title = link.textContent + ' · ' + message + (count > 1 ? '（共 ' + count + ' 项）' : '');
      link.setAttribute('aria-description', link.title);
    } else {
      delete link.dataset.badge;
      delete link.dataset.count;
      link.removeAttribute('title');
      link.removeAttribute('aria-description');
    }
  }
  ctx.provide('navigation.ui', {register, defer, open, badge, pageContext,
    current: () => entries.get(active)?.deferred ? null : active,
    onRoute(listener) { routes.add(listener); return () => routes.delete(listener); },
    workdirChanged: path => entries.get(active)?.workdirChanged?.(path),
    filesChanged: event => entries.get(active)?.filesChanged?.(event),
    refreshLayout: dock.layout, revealPage: dock.revealPage, attachChat: dock.attach, showChat: () => dock.setChat(true)});
}
