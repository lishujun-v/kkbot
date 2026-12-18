import {element, icon} from '../workbench/dom.js';
import {fileBrowser} from '../workbench/files.js';
import {createGraph} from './graph.js';

export const name = 'materials';
export const inject = ['dom', 'navigation.ui', 'message.renderer', 'chat.references'];

function button(label, glyph, className, iconOnly = false) {
  const control = element('button', className);
  control.type = 'button';
  if (glyph) control.innerHTML = icon(glyph);
  if (iconOnly) {
    control.title = label;
    control.setAttribute('aria-label', label);
  } else control.append(document.createTextNode(label));
  return control;
}

const categories = {fact: '事实', concept: '概念', technique: '方法', principle: '原理', reference: '资料'};
const categoryName = value => Object.hasOwn(categories, value) ? categories[value] : value;

function title(entry, limit = 38) {
  const line = (entry.preview ?? entry.content).trim().split(/\r?\n/, 1)[0]
    .replace(/^\s*(?:#+\s*|[-*>]\s+)/, '').replace(/\*\*|__|`/g, '');
  const label = line.split(/[:：。]/, 1)[0].trim() || line || '知识条目';
  return label.length > limit ? label.slice(0, limit) + '…' : label;
}

async function read(path, signal, params = {}) {
  const query = new URLSearchParams(params).toString();
  const response = await fetch('/api/materials/knowledge' + path + (query ? '?' + query : ''), {signal});
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error ?? '暂时无法读取知识，请重试。');
  }
  return response.json();
}

function safeWebURL(value) {
  try {
    const url = new URL(value);
    if (['https:', 'http:'].includes(url.protocol)) return url.href;
  } catch {
    // A source may be a plain document title.
  }
  return null;
}

export function apply(ctx) {
  const navigation = ctx.get('navigation.ui');
  const references = ctx.get('chat.references');
  const renderer = ctx.get('message.renderer');
  const workdir = ctx.get('dom').byId('workdir');
  const panel = element('section', 'rail-page materials-page');
  panel.setAttribute('aria-label', '资料空间');

  const header = element('header', 'rail-page-heading');
  const search = element('form', 'materials-search');
  search.setAttribute('role', 'search');
  search.innerHTML = icon('search');
  const input = element('input');
  input.type = 'search';
  input.placeholder = '搜索知识';
  input.setAttribute('aria-label', '搜索知识');
  input.maxLength = 512;
  search.append(input);

  const tabs = element('div', 'materials-tabs');
  const tabKnowledge = button('知识');
  const tabFiles = button('文件');
  tabs.append(tabKnowledge, tabFiles);

  const workspace = element('div', 'materials-workspace');
  const main = element('section', 'materials-main');
  const tools = element('div', 'materials-view');
  const graphButton = button('3D 图谱', 'network', '', true);
  const listButton = button('列表', 'list', '', true);
  for (const control of [graphButton, listButton]) control.append(element('span', '', control.title));
  tools.append(graphButton, listButton);
  header.append(tabs, tools, search);

  const drawing = element('div', 'materials-drawing');
  const canvas = element('canvas', 'materials-canvas');
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label', '三维知识图谱，方向键旋转，加减键缩放，0 重置视角。可切换列表浏览节点。');
  const graphStatus = element('p', 'materials-graph-status');
  graphStatus.setAttribute('role', 'status');
  const graphFooter = element('div', 'materials-graph-footer');
  const instructions = element('span');
  instructions.innerHTML = icon('mouse');
  instructions.append('拖动旋转 · 滚轮缩放');
  const controls = element('div', 'materials-controls');
  const zoomIn = button('放大', 'plus', '', true);
  const zoomOut = button('缩小', 'minus', '', true);
  const fit = button('适应画布', 'maximize', '', true);
  const reset = button('重置视角');
  controls.append(zoomIn, zoomOut, fit, reset);
  graphFooter.append(instructions, controls);
  drawing.append(canvas, graphStatus, graphFooter);

  const list = element('div', 'materials-list');
  const filters = element('div', 'materials-filters');
  const category = element('select');
  const project = element('select');
  category.setAttribute('aria-label', '知识分类');
  project.setAttribute('aria-label', '知识项目');
  category.add(new Option('全部分类', ''));
  project.add(new Option('全部项目', ''));
  filters.append(category, project);
  const results = element('div', 'materials-results');
  const listStatus = element('p', 'materials-list-status');
  listStatus.setAttribute('role', 'status');
  const loadMore = button('加载更多', '', 'materials-more');
  loadMore.hidden = true;
  list.append(filters, results, listStatus, loadMore);
  main.append(drawing, list);

  const detail = element('aside', 'materials-detail');
  detail.setAttribute('aria-label', '知识详情');
  workspace.append(main, detail);

  const browser = fileBrowser(renderer, reference => {
    const added = references.add(reference);
    if (added) {
      navigation.showChat();
      ctx.get('dom').byId('prompt').focus();
    }
    return added;
  });
  panel.append(header, workspace, browser.pane);

  let fileRoot;
  let tab = 'knowledge', view = 'graph', active = false;
  let focus = null, displayed = null, overview = null;
  let entries = [], nextAfter = null;
  let timer, listRequest, detailRequest, overviewRequest, filterRequest;
  const graph = createGraph(canvas, select, entry => title(entry, 26));

  function showModes() {
    const files = tab === 'files';
    tabKnowledge.setAttribute('aria-pressed', String(!files));
    tabFiles.setAttribute('aria-pressed', String(files));
    graphButton.setAttribute('aria-pressed', String(view === 'graph'));
    listButton.setAttribute('aria-pressed', String(view === 'list'));
    tools.hidden = files;
    workspace.hidden = files;
    browser.pane.hidden = !files;
    drawing.hidden = view !== 'graph';
    list.hidden = view !== 'list';
  }

  function openTab(next) {
    tab = next;
    showModes();
    if (tab === 'files') {
      fileRoot = workdir.value.trim();
      browser.setWorkdir(fileRoot);
      browser.load();
    } else if (!overview) loadOverview();
  }

  function switchView(next) {
    const fromFiles = tab !== 'knowledge';
    if (fromFiles) openTab('knowledge');
    if (view === next && !fromFiles) return;
    view = next;
    showModes();
    if (view === 'list') {
      loadFilters();
      loadList();
    } else {
      if (!overview) loadOverview();
      graph.reset();
    }
  }

  function showGraph() {
    const nodes = new Map((overview?.entries ?? []).map(entry => [entry.id, entry]));
    const edges = new Map((overview?.edges ?? []).map(edge => [edge.id, edge]));
    if (displayed) {
      nodes.set(displayed.node.id, displayed.node);
      for (const {edge_id, source_id, target_id, relation, ...entry} of displayed.entries.slice(0, 24)) {
        nodes.set(entry.id, entry);
        edges.set(edge_id, {id: edge_id, source_id, target_id, relation});
      }
    }
    graph.set([...nodes.values()], [...edges.values()], focus);
    const status = !overview ? '正在读取知识…'
      : nodes.size === 0 ? '还没有保存的知识。'
      : edges.size === 0 ? '目前没有已保存的关联。点击节点可查看知识。'
      : overview.partial ? '图谱展示近期知识，可搜索定位其他条目。' : '';
    graphStatus.textContent = status;
    graphStatus.hidden = !status;
  }

  async function loadOverview() {
    overviewRequest?.abort();
    const {signal} = (overviewRequest = new AbortController());
    if (!overview) showGraph();
    try {
      overview = await read('/graph', signal);
      if (signal.aborted) return;
      if (focus === null && overview.entries.length) {
        const degree = new Map();
        for (const edge of overview.edges) {
          for (const id of [edge.source_id, edge.target_id]) degree.set(id, (degree.get(id) ?? 0) + 1);
        }
        const ranked = [...overview.entries].sort((a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0));
        select(ranked[0].id);
      }
      if (!focus && !overview.entries.length) detailNotice('还没有可查看的知识。');
      showGraph();
    } catch (error) {
      if (signal.aborted) return;
      const retry = button('重试', 'refresh-cw');
      retry.onclick = loadOverview;
      graphStatus.replaceChildren(error.message + ' ', retry);
      graphStatus.hidden = false;
    }
  }

  function detailNotice(message, label, action) {
    detail.replaceChildren(element('p', 'materials-list-status', message));
    if (action) {
      const retry = button(label, 'refresh-cw', 'materials-more');
      retry.onclick = action;
      detail.append(retry);
    }
  }

  function renderDetail() {
    if (!displayed) return;
    const {node} = displayed;
    const name = title(node, 54);
    const heading = element('h2', '', name);
    const meta = element('div', 'materials-meta');
    meta.innerHTML = icon('layers');
    meta.append([categoryName(node.category), node.project || '已保存'].join(' · '));
    const content = element('div', 'materials-content');
    content.innerHTML = renderer.render(node.content);
    detail.replaceChildren(heading, meta, content);

    if (node.source) {
      const source = element('section', 'materials-detail-section');
      source.append(element('h3', '', '来源'));
      const href = safeWebURL(node.source);
      const item = href ? element('a', 'materials-detail-row') : element('div', 'materials-detail-row');
      if (href) {
        item.href = href;
        item.target = '_blank';
        item.rel = 'noopener noreferrer';
      }
      item.innerHTML = icon('file');
      item.append(element('span', 'materials-row-fit', node.source));
      if (href) item.insertAdjacentHTML('beforeend', icon('chevron-right'));
      source.append(item);
      detail.append(source);
    }

    const related = element('section', 'materials-detail-section');
    related.append(element('h3', '', '关联知识'));
    for (const entry of displayed.entries) {
      const row = button('', '', 'materials-detail-row');
      row.append(element('span', 'materials-relation', entry.relation),
        element('span', 'materials-direction', entry.source_id === node.id ? '→' : '←'),
        element('span', 'materials-row-fit', title(entry)));
      row.insertAdjacentHTML('beforeend', icon('chevron-right'));
      row.onclick = () => select(entry.id);
      related.append(row);
    }
    if (!displayed.entries.length) related.append(element('p', 'materials-list-status', '暂无关联知识'));
    if (displayed.next_after !== null) {
      const more = button('查看更多关联', '', 'materials-more');
      more.onclick = () => select(node.id, displayed.next_after);
      related.append(more);
    }
    detail.append(related);
  }

  async function select(id, after = 0) {
    detailRequest?.abort();
    const {signal} = (detailRequest = new AbortController());
    focus = id;
    if (!after) detailNotice('正在读取知识…');
    markSelection();
    try {
      const page = await read('/' + id, signal, {after});
      if (signal.aborted) return;
      displayed = after ? {...page, entries: [...displayed.entries, ...page.entries]} : page;
      renderDetail();
      showGraph();
    } catch (error) {
      if (signal.aborted) return;
      if (!after && displayed?.node.id !== id) displayed = null;
      detailNotice(error.message, '重试', () => select(id, after));
      showGraph();
    }
  }

  function markSelection() {
    for (const child of results.children) {
      child.setAttribute('aria-pressed', String(Number(child.dataset.id) === focus));
    }
  }

  async function loadFilters() {
    filterRequest?.abort();
    const {signal} = (filterRequest = new AbortController());
    try {
      const facets = await read('/filters', signal);
      if (signal.aborted) return;
      for (const [selectControl, values, caption] of [[category, facets.category, '全部分类'], [project, facets.project, '全部项目']]) {
        const value = selectControl.value;
        selectControl.replaceChildren(new Option(caption, ''), ...values.map(item =>
          new Option(selectControl === category ? categoryName(item) : item, item)));
        if (values.includes(value)) selectControl.value = value;
      }
    } catch {
      // Keyword search remains available if reading filter options fails.
    }
  }

  function renderList() {
    results.replaceChildren();
    for (const entry of entries) {
      const row = button('', '', 'materials-result');
      row.dataset.id = entry.id;
      row.append(element('strong', '', title(entry)),
        element('span', 'materials-result-excerpt', entry.preview + (entry.truncated ? '…' : '')),
        element('small', '', [categoryName(entry.category), entry.project].filter(Boolean).join(' · ')));
      row.onclick = () => select(entry.id);
      results.append(row);
    }
    markSelection();
  }

  async function loadList(after = 0) {
    clearTimeout(timer);
    listRequest?.abort();
    const {signal} = (listRequest = new AbortController());
    if (!after) {
      entries = [];
      renderList();
    }
    loadMore.hidden = true;
    listStatus.textContent = '正在搜索…';
    try {
      const page = await read('', signal, {query: input.value.trim(), category: category.value, project: project.value, after});
      if (signal.aborted) return;
      entries = [...entries, ...page.entries];
      nextAfter = page.next_after;
      renderList();
      loadMore.hidden = nextAfter === null;
      listStatus.textContent = entries.length ? '' : '没有找到匹配的知识。';
      if (!after && entries.length && !entries.some(entry => entry.id === focus)) select(entries[0].id);
    } catch (error) {
      if (signal.aborted) return;
      const retry = button('重试', 'refresh-cw');
      retry.onclick = () => loadList(after);
      listStatus.replaceChildren(error.message + ' ', retry);
    }
  }

  input.oninput = () => {
    listRequest?.abort();
    clearTimeout(timer);
    timer = setTimeout(() => view === 'list' && tab === 'knowledge' ? loadList() : switchView('list'), 160);
  };
  search.onsubmit = event => {
    event.preventDefault();
    clearTimeout(timer);
    if (view === 'list' && tab === 'knowledge') loadList();
    else switchView('list');
  };
  tabKnowledge.onclick = () => openTab('knowledge');
  tabFiles.onclick = () => openTab('files');
  graphButton.onclick = () => switchView('graph');
  listButton.onclick = () => switchView('list');
  zoomIn.onclick = () => graph.zoom(1.25);
  zoomOut.onclick = () => graph.zoom(.8);
  reset.onclick = graph.reset;
  fit.onclick = graph.fit;
  category.onchange = project.onchange = () => loadList();
  loadMore.onclick = () => loadList(nextAfter);
  detailNotice('选择知识节点查看详情。');
  showModes();

  function leave() {
    active = false;
    clearTimeout(timer);
    for (const request of [listRequest, detailRequest, overviewRequest, filterRequest]) request?.abort();
  }
  ctx.onDispose(() => { leave(); browser.dispose(); graph.dispose(); });
  ctx.onDispose(navigation.register({
    id: 'materials', panel,
    workdirChanged(path) {
      if (tab === 'files' && path !== fileRoot) openTab('files');
    },
    filesChanged: browser.filesChanged,
    context(path) {
      if (tab === 'files') return {tab, files: path === fileRoot ? browser.context() : undefined};
      const selected = displayed?.node.id === focus ? displayed : null;
      return {tab, view, search: input.value, category: category.value, project: project.value,
        node: selected?.node, related: selected?.entries.slice(0, 16).map(({id, relation, preview}) => ({id, relation, preview})),
        results: view === 'list' ? entries.slice(0, 20).map(({id, preview}) => ({id, preview})) : undefined};
    },
    enter() {
      if (active) return;
      active = true;
      if (tab === 'files') openTab('files');
      else {
        loadOverview();
        if (focus) select(focus);
        if (view === 'list') { loadFilters(); loadList(); }
      }
    },
    leave,
  }));
}
