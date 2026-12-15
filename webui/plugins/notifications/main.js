export const name = 'notifications';
export const inject = ['navigation.ui'];

const labels = {
  response: '任务已完成', error: '任务执行失败', interrupted: '任务已中断', cancelled: '任务已取消',
  completed: '讨论已完成', failed: '讨论失败', files: '工作区文件有改动',
  knowledge: '知识图谱已更新', published: '有新发布的应用', plugins: '插件状态已更新',
  approval_request: '等待授权', user_question: '等待回答',
};
const storageKey = 'kkbot.notifications.read';

export function apply(ctx) {
  const nav = ctx.get('navigation.ui');
  const controller = new AbortController();
  const {signal} = controller;
  const subscriptions = new Map();
  const sessions = new Map();
  let snapshot = {latest: [], pending: []};
  let read = new Set(), marked = new Set(), currentSession;
  let socket, timer, delay = 1000;

  function syncRead() {
    try {
      const stored = JSON.parse(localStorage.getItem(storageKey));
      if (stored?.epoch === snapshot.epoch && Array.isArray(stored?.read)) {
        for (const revision of stored.read) read.add(revision);
      }
    } catch { /* Private browsing can disable storage. */ }
  }

  function render() {
    const active = document.hidden ? null : nav.current();
    const groups = new Map();
    const previous = new Map(sessions);
    sessions.clear();
    function add({page, kind, subject}, pending) {
      const message = labels[kind] || '有新消息';
      const group = groups.get(page) || {count: 0};
      if (pending && !group.pending) group.count = 0;
      group.count++;
      if (pending || !group.pending) Object.assign(group, {message, pending});
      groups.set(page, group);
      if (page === 'home' && subject) sessions.set(subject, message);
    }
    let changed = false;
    for (const item of snapshot.latest) {
      if (read.has(item.revision)) continue;
      if (active === item.page && (active !== 'home' || !item.subject || item.subject === currentSession)) {
        read.add(item.revision);
        changed = true;
      } else add(item, false);
    }
    if (changed) {
      syncRead();
      try { localStorage.setItem(storageKey, JSON.stringify({epoch: snapshot.epoch, read: [...read]})); } catch {}
    }
    for (const item of snapshot.pending) add(item, true);
    for (const id of marked) if (!groups.has(id)) nav.badge(id, 0);
    for (const [id, {count, message, pending}] of groups) {
      nav.badge(id, count, message, pending ? 'action' : 'update');
    }
    marked = new Set(groups.keys());
    if (previous.size !== sessions.size || [...sessions].some(([id, value]) => previous.get(id) !== value)) {
      for (const fn of subscriptions.get('home') || []) fn();
    }
  }

  function receive({data}) {
    const next = JSON.parse(data);
    const same = next.epoch === snapshot.epoch;
    const prior = new Set(same ? snapshot.latest.map(item => item.revision) : []);
    snapshot = next;
    if (!same) read.clear();
    syncRead();
    read = new Set(next.latest.map(item => item.revision).filter(id => read.has(id)));
    render();
    for (const item of next.latest) {
      if (item.page === 'home' || prior.has(item.revision)) continue;
      for (const fn of subscriptions.get(item.page) || []) fn();
    }
  }

  function connect() {
    const url = new URL('/api/notifications', location.href);
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    socket = new WebSocket(url);
    socket.onmessage = event => { delay = 1000; receive(event); };
    socket.onclose = () => {
      if (signal.aborted) return;
      timer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 30000);
    };
  }

  ctx.provide('notifications.ui', {
    selectSession(id) { currentSession = id; render(); },
    sessionHint: id => sessions.get(id),
    subscribe(page, fn) {
      if (!subscriptions.has(page)) subscriptions.set(page, new Set());
      const listeners = subscriptions.get(page);
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  });
  ctx.onDispose(nav.onRoute(render));
  document.addEventListener('visibilitychange', render, {signal});
  window.addEventListener('storage', event => {
    if (event.key === storageKey) { syncRead(); render(); }
  }, {signal});
  connect();
  ctx.onDispose(() => {
    controller.abort();
    clearTimeout(timer);
    socket.onmessage = null;
    socket.close();
    for (const id of marked) nav.badge(id, 0);
  });
}
