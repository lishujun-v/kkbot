import {element} from '../workbench/dom.js';

export const name = 'evolution-indicator';
export const inject = ['navigation.ui'];

export function apply(ctx) {
  const nav = ctx.get('navigation.ui');
  const key = 'kkbot.evolution.read';
  const controller = new AbortController();
  let updates = [], read = new Set(), generation = 0;
  function syncRead() {
    try {
      const stored = JSON.parse(localStorage.getItem(key));
      if (Array.isArray(stored)) read = new Set(stored);
    } catch { /* Keep in-memory reads when storage is unavailable. */ }
  }

  function render() {
    const unread = updates.some(token => !read.has(token));
    const viewing = !document.hidden && nav.current() === 'evolution';
    if (viewing && unread) {
      read = new Set(updates);
      try { localStorage.setItem(key, JSON.stringify(updates)); } catch {}
    }
    nav.badge('evolution', unread && !viewing ? 1 : 0, '有新的待处理任务', 'update');
  }

  function update(data) {
    generation++;
    updates = data.updates ?? (data.attention ? ['legacy:' + data.attention] : []);
    render();
  }

  syncRead();
  ctx.provide('evolution.indicator', {update});
  ctx.onDispose(nav.onRoute(render));
  document.addEventListener('visibilitychange', render, {signal: controller.signal});
  window.addEventListener('storage', event => {
    if (event.key === key) { syncRead(); render(); }
  }, {signal: controller.signal});

  async function updateIndicator() {
    const request = ++generation;
    if (document.hidden) return;
    try {
      const result = await fetch('/api/evolution/indicator', {cache: 'no-store'});
      if (!result.ok) return;
      const data = await result.json();
      if (request === generation) update(data);
      if (data.preview && !document.querySelector('.evolution-trial-label')) {
        const response = await fetch('/api/evolution-preview');
        if (!response.ok) return;
        const {label} = await response.json();
        document.title = 'KKBot 试用 · ' + label;
        document.querySelector('.rail-footer').prepend(element('span', 'evolution-trial-label', '试用 ' + label.split(' · ')[0]));
      }
    } catch { /* Keep navigation usable while the backend is reconnecting. */ }
  }

  updateIndicator();
  const timer = setInterval(() => {
    if (nav.current() !== 'evolution') updateIndicator();
  }, 7000);
  ctx.onDispose(() => {
    generation++;
    clearInterval(timer);
    controller.abort();
    nav.badge('evolution', 0);
  });
}
