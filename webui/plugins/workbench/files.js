import {element, endpoint, icon, iconButton} from './dom.js';
import {isHTML, mountPreview, renderFile} from './preview.js';

export function fileBrowser(renderer, addReference) {
  const pane = element('section', 'workbench-pane workbench-files');
  const directory = element('section', 'workbench-directory');
  directory.setAttribute('aria-label', '文件目录');
  const bar = element('div', 'workbench-bar');
  const title = element('strong', 'workbench-path');
  const refresh = iconButton('刷新文件树', 'refresh-cw');
  bar.append(title, refresh);
  const tree = element('div', 'workbench-file-tree');
  directory.append(bar, tree);

  const viewer = element('section', 'workbench-file-viewer');
  viewer.setAttribute('aria-label', '文件预览');
  const previewBar = element('div', 'workbench-bar');
  const filename = element('strong', 'workbench-path');
  const display = element('button', 'workbench-view-switch', '源码');
  display.type = 'button';
  display.hidden = true;
  const reload = iconButton('刷新文件', 'refresh-cw');
  const close = iconButton('关闭文件预览', 'x');
  previewBar.append(filename, display, reload, close);
  const preview = element('div', 'workbench-preview');
  preview.tabIndex = 0;
  viewer.append(previewBar, preview);
  pane.append(directory, viewer);

  let workdir = '', root = '', loaded = false, path = '', previewRequest;
  let listing = new AbortController(), selectedRow;
  const expanded = new Set();
  const status = text => element('p', 'workbench-note', text);

  async function request(operation, target, signal, options) {
    const response = await fetch(endpoint(operation, workdir, {path: target, ...options}), {signal});
    if (!response.ok) {
      if ([413, 415, 503, 504].includes(response.status)) throw new Error(await response.text());
      const errors = {400: '工作目录不可访问，请检查对话中的工作目录。', 404: '文件或目录已移动、删除或不可访问。'};
      throw new Error(errors[response.status] || '无法读取工作目录，请刷新重试。');
    }
    return response;
  }

  function show() {
    viewer.hidden = !path;
    pane.classList.toggle('has-file-preview', Boolean(path));
    const location = root || workdir;
    title.textContent = location.split('/').filter(Boolean).at(-1) || '工作目录';
    title.title = location;
    filename.textContent = path.split('/').at(-1);
    filename.title = path ? location.replace(/\/$/, '')+'/'+path : '';
  }

  function clearPreview() {
    previewRequest?.abort();
    display.hidden = true;
    display.onclick = null;
    preview.removeAttribute('aria-busy');
    preview.replaceChildren();
  }

  async function openFile(file, button) {
    clearPreview();
    selectedRow?.removeAttribute('aria-current');
    selectedRow = button;
    selectedRow?.setAttribute('aria-current', 'true');
    path = file;
    show();
    const {signal} = (previewRequest = new AbortController());
    preview.setAttribute('aria-busy', 'true');
    const loading = status('正在加载文件…');
    loading.setAttribute('role', 'status');
    preview.replaceChildren(loading);
    preview.scrollTop = 0;
    try {
      const response = await request('preview', file, signal, isHTML(file) ? {assets: '1'} : undefined);
      const content = await renderFile(response, file.split('/').at(-1), renderer, signal, true);
      if (!content || signal.aborted) return;
      mountPreview(content, {preview, viewer, display, signal, addReference,
        path: root && root.replace(/\/$/, '')+'/'+file});
    } catch (error) {
      if (!signal.aborted) {
        const message = status(error.message);
        message.setAttribute('role', 'status');
        preview.replaceChildren(message);
      }
    } finally {
      if (!signal.aborted) preview.removeAttribute('aria-busy');
    }
  }

  async function list(container, parent) {
    const {signal} = listing;
    container.replaceChildren(status('正在读取目录…'));
    try {
      const data = await (await request('files', parent, signal)).json();
      if (signal.aborted) return;
      if (!parent) {
        root = data.root;
        show();
      }
      const fragment = document.createDocumentFragment();
      for (const entry of data.entries) {
        const target = parent ? parent+'/'+entry.name : entry.name;
        const folder = entry.type === 'directory';
        const row = element(folder ? 'summary' : 'button', 'workbench-file-row');
        row.title = entry.name;
        row.innerHTML = folder ? icon('chevron-right')+icon('folder') : icon('file');
        row.append(element('span', 'workbench-filename', entry.name));
        if (folder) {
          const branch = element('details');
          const children = element('div', 'workbench-file-children');
          branch.append(row, children);
          branch.ontoggle = () => {
            if (!branch.isConnected) return;
            if (branch.open) {
              expanded.add(target);
              if (!children.hasChildNodes()) list(children, target);
            } else {
              expanded.delete(target);
            }
          };
          branch.open = expanded.has(target);
          fragment.append(branch);
        } else {
          row.type = 'button';
          if (target === path) {
            selectedRow = row;
            row.setAttribute('aria-current', 'true');
          }
          row.onclick = () => openFile(target, row);
          fragment.append(row);
        }
      }
      if (!data.entries.length) fragment.append(status('此目录为空。'));
      if (data.incomplete) fragment.append(status('目录内容较多，仅显示部分文件。'));
      container.replaceChildren(fragment);
    } catch (error) {
      if (!signal.aborted) container.replaceChildren(status(error.message));
    }
  }

  function reset() {
    listing.abort();
    listing = new AbortController();
    clearPreview();
    root = path = '';
    selectedRow = null;
    expanded.clear();
    loaded = false;
    tree.replaceChildren();
    show();
  }

  function load() {
    if (loaded) return;
    loaded = true;
    list(tree, '');
  }

  close.onclick = () => {
    clearPreview();
    path = '';
    show();
    selectedRow?.removeAttribute('aria-current');
    (selectedRow?.isConnected ? selectedRow : refresh).focus();
    selectedRow = null;
  };
  function refreshTree() {
    listing.abort();
    listing = new AbortController();
    selectedRow = null;
    list(tree, '');
  }
  refresh.onclick = refreshTree;
  reload.onclick = () => openFile(path, selectedRow);
  show();

  return {pane, load, filesChanged(event) {
    if (!loaded || event.workdir !== (root || workdir) || !event.files.length) return;
    refreshTree();
    if (path && event.files.some(file => file.path === path)) openFile(path, null);
  }, context: () => ({
    file: path, directories: [...expanded].filter(dir => {
      for (let i = dir.indexOf('/'); i >= 0; i = dir.indexOf('/', i + 1)) {
        if (!expanded.has(dir.slice(0, i))) return false;
      }
      return true;
    }).slice(-6),
  }), setWorkdir(value) {
    if (value === workdir) return;
    workdir = value;
    reset();
  }, dispose: reset};
}
