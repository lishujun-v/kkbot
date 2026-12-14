export const name = 'inspection';
export const inject = ['dom', 'navigation.ui'];
export function apply(ctx) {
const $ = ctx.get('dom').byId;
const escapeHTML = ctx.get('dom').escapeHTML;
// Static declarations include task plugins even when no task is running.
let pluginGraph = null, selectedPlugin = null, zoom = 1, mapWidth = 0, mapHeight = 0;
const navigation = ctx.get('navigation.ui');
ctx.provide('inspection.ui', {open: () => navigation.open('plugins')});
ctx.onDispose(navigation.register({
  id: 'plugins', label: '插件', icon: 'puzzle', order: 30, panel: $('plugins-page'), enter: refreshPlugins,
  chatHost: () => $('plugins-page').querySelector('.plugin-flow-bar'),
  context() {
    const plugins = pluginGraph?.plugins ?? [];
    const selected = plugins.find(item => item.id === selectedPlugin);
    return {selected: selected && {id: selected.id, name: selected.name, status: selected.status,
      inject: selected.inject, provides: selected.provides}, plugins: plugins.map(item => item.name)};
  },
}));
$('plugins-refresh').onclick = refreshPlugins;
const canvas = $('plugins-canvas');
function setZoom(value) {
  const old = zoom;
  zoom = Math.max(.25, Math.min(2, value));
  const centerX = (canvas.scrollLeft + canvas.clientWidth / 2) / old;
  const centerY = (canvas.scrollTop + canvas.clientHeight / 2) / old;
  const wrap = canvas.querySelector('.plugin-map-wrap');
  const map = canvas.querySelector('.plugin-map');
  if (wrap && map) {
    wrap.style.width = `${mapWidth * zoom}px`; wrap.style.height = `${mapHeight * zoom}px`;
    map.style.transform = `scale(${zoom})`;
    canvas.scrollLeft = centerX * zoom - canvas.clientWidth / 2;
    canvas.scrollTop = centerY * zoom - canvas.clientHeight / 2;
  }
  $('plugins-zoom-reset').textContent = `${Math.round(zoom * 100)}%`;
}
$('plugins-zoom-out').onclick = () => setZoom(zoom / 1.2);
$('plugins-zoom-in').onclick = () => setZoom(zoom * 1.2);
$('plugins-zoom-reset').onclick = () => setZoom(1);
$('plugins-fit').onclick = () => { if (mapWidth && mapHeight) { setZoom(Math.min(canvas.clientWidth / mapWidth, canvas.clientHeight / mapHeight, 1)); canvas.scrollLeft = 0; canvas.scrollTop = 0; } };
canvas.addEventListener('wheel', event => {
  if (!event.ctrlKey && !event.metaKey) return;
  event.preventDefault(); setZoom(zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1));
}, {passive: false});
async function refreshPlugins() {
  $('plugins-live').textContent = '正在加载…';
  try {
    const response = await fetch('/api/plugins', {cache:'no-store'});
    if (!response.ok) throw new Error('插件观测服务不可用');
    pluginGraph = (await response.json()).graph;
    $('plugins-live').textContent = `${pluginGraph.plugins.length} 个插件 · 静态依赖`;
    renderPlugins();
  } catch (_) { $('plugins-live').textContent = '加载失败，请检查服务并重试'; }
}
function renderPlugins() {
  if (!pluginGraph) return;
  const scope = pluginGraph;
  const levels = new Map(scope.plugins.map(p => [p.id, 0]));
  for (let i = 0; i < scope.plugins.length; i++) for (const edge of scope.edges) {
    if (edge.from !== edge.to) levels.set(edge.to, Math.min(scope.plugins.length - 1, Math.max(levels.get(edge.to) || 0, (levels.get(edge.from) || 0) + 1)));
  }
  const columns = new Map();
  for (const plugin of scope.plugins) { const level = levels.get(plugin.id); if (!columns.has(level)) columns.set(level, []); columns.get(level).push(plugin); }
  const gapX = 210, gapY = 76, width = Math.max(440, columns.size * gapX + 30);
  const height = Math.max(150, ...[...columns.values()].map(col => col.length * gapY + 32));
  mapWidth = width; mapHeight = height;
  const positions = new Map(); let column = 0;
  for (const level of [...columns.keys()].sort((a, b) => a - b)) { columns.get(level).forEach((p, row) => positions.set(p.id, {x: 24 + column * gapX, y: 20 + row * gapY})); column++; }
  const lines = scope.edges.map(edge => { const a = positions.get(edge.from), b = positions.get(edge.to); if (!a || !b) return ''; const x1=a.x+164, y1=a.y+25, x2=b.x, y2=b.y+25; return `<path d="M${x1} ${y1} C${x1+22} ${y1} ${x2-22} ${y2} ${x2} ${y2}"/>`; }).join('');
  const scrollLeft = canvas.scrollLeft, scrollTop = canvas.scrollTop;
  const focused = canvas.contains(document.activeElement) ? document.activeElement.dataset.plugin : null;
  canvas.innerHTML = `<div class="plugin-map-wrap" style="width:${width * zoom}px;height:${height * zoom}px"><div class="plugin-map" style="width:${width}px;height:${height}px;transform:scale(${zoom})"><svg aria-hidden="true" width="${width}" height="${height}"><defs><marker id="dependency-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0 L8 4 L0 8 Z"/></marker></defs><g marker-end="url(#dependency-arrow)">${lines}</g></svg>${scope.plugins.map(p => { const pos=positions.get(p.id); return `<button class="plugin-node ${p.status === '未启用' ? 'is-other' : 'is-active'} ${selectedPlugin === p.id ? 'is-selected' : ''}" style="left:${pos.x}px;top:${pos.y}px" data-plugin="${escapeHTML(p.id)}"><span class="plugin-indicator"></span><span>${escapeHTML(p.name)}<small>${escapeHTML(p.status)}</small></span></button>`; }).join('')}</div></div>`;
  canvas.scrollLeft = scrollLeft; canvas.scrollTop = scrollTop;
  if (focused) [...canvas.querySelectorAll('[data-plugin]')].find(b => b.dataset.plugin === focused)?.focus({preventScroll:true});
  canvas.querySelectorAll('[data-plugin]').forEach(button => button.onclick = () => { selectedPlugin = button.dataset.plugin; renderPlugins(); });
  const plugin = scope.plugins.find(p => p.id === selectedPlugin);
  $('plugins-detail').innerHTML = plugin ? `<strong>${escapeHTML(plugin.name)}</strong><span>${escapeHTML(plugin.status)}</span><div>入口 <code>${escapeHTML(plugin.id)}</code></div><div>依赖服务 <code>${plugin.inject.length ? plugin.inject.map(escapeHTML).join('、') : '无'}</code></div><div>提供服务 <code>${plugin.provides.length ? plugin.provides.map(escapeHTML).join('、') : '无'}</code></div>${plugin.unavailable ? '<div>未加载的第三方插件无法读取服务声明</div>' : ''}` : '选择插件，查看入口和服务声明。';
}

}
