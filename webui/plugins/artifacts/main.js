import {bindRightPanel} from '../../core/right-panel.js';
import {changesPane, changeRuns} from './changes.js';
import {isHTML, mountPreview, renderFile} from '../workbench/preview.js';
export const name = 'artifacts';
export const inject = ['message.renderer'];

function icon(name) {
  return '<svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#'+name+'"></use></svg>';
}

export function workspaceFiles(session) {
  const files = new Map();
  let incomplete = false;
  for (const run of session?.runs || []) {
    const event = run.events?.findLast(event => event.type === 'workspace_files');
    if (!event) continue;
    incomplete ||= Boolean(event.incomplete);
    for (const file of runFiles(run, event)) {
      files.delete(file.key);
      files.set(file.key, file);
    }
  }
  return {files: Array.from(files.values()).reverse(), incomplete};
}

function runFiles(run, event = run.events?.findLast(event => event.type === 'workspace_files')) {
  if (!event) return [];
  const workdir = event.workdir || run.workdir;
  return event.files.map(file => ({...file, workdir, runId: run.id, key: JSON.stringify([workdir, file.path])}));
}

export function resolveDeliveryPath(files, candidate, isLink) {
  const match = path => {
    const file = files.find(file => file.path === path.replace(/^\.\//, '') || (
      file.workdir && file.workdir.replace(/\/$/, '')+'/'+file.path === path
    ));
    return file?.path;
  };
  const direct = match(candidate);
  if (direct || !isLink || !candidate.includes('%')) return direct;
  try { return match(decodeURIComponent(candidate)); }
  catch (error) {
    if (!(error instanceof URIError)) throw error;
  }
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text) node.textContent = text;
  return node;
}

function button(label, glyph) {
  const node = element('button', 'artifact-icon-button');
  node.type = 'button';
  node.title = label;
  node.setAttribute('aria-label', label);
  node.innerHTML = icon(glyph);
  return node;
}

function formatSize(size) {
  if (size < 1024) return size+' B';
  if (size < 1024 ** 2) return (size / 1024).toFixed(1)+' KB';
  return (size / 1024 ** 2).toFixed(1)+' MB';
}

const statusLabels = {added: '新增', modified: '修改', deleted: '删除'};

export function apply(ctx) {
  const renderer = ctx.get('message.renderer');
  ctx.provide('task.artifacts', {attach(toolbar, workspace, onOpen, addReference) {
    const toggle = button('打开任务侧栏', 'panel-right');
    toggle.classList.add('artifact-toggle');
    toggle.setAttribute('aria-controls', 'task-artifacts');
    toggle.setAttribute('aria-expanded', 'false');
    toolbar.append(toggle);

    const panel = element('aside', 'artifact-panel right-panel');
    panel.id = 'task-artifacts';
    panel.hidden = true;
    panel.setAttribute('aria-label', '任务侧栏');
    const header = element('header', 'artifact-header');
    const browseButton = button('任务文件', 'folder');
    browseButton.setAttribute('aria-controls', 'artifact-file-list');
    const tabList = element('div', 'artifact-tabs');
    tabList.setAttribute('role', 'tablist');
    tabList.setAttribute('aria-label', '打开的预览');
    const download = element('a', 'artifact-icon-button');
    download.title = '下载当前文件';
    download.setAttribute('aria-label', download.title);
    download.innerHTML = icon('download');
    const closeButton = button('关闭任务侧栏', 'x');
    const list = element('div', 'artifact-list');
    list.id = 'artifact-file-list';
    const changes = changesPane();
    const history = element('details', 'artifact-changes');
    history.append(element('summary', '', '文件改动'), changes.pane);
    let revealDiff;
    header.append(browseButton, tabList, download, closeButton);
    panel.append(header, list);
    const divider = element('div', 'artifact-divider right-panel-divider');
    divider.tabIndex = 0;
    divider.setAttribute('role', 'separator');
    divider.setAttribute('aria-label', '调整任务侧栏宽度');
    divider.setAttribute('aria-orientation', 'vertical');
    divider.setAttribute('aria-controls', panel.id);
    workspace.append(panel, divider);

    const geometry = bindRightPanel(toolbar, workspace, panel, divider, 'artifact');

    let session = null, activeTab = null, browsing = true, nextTabId = 0;
    const tabs = new Map();
    const tabKey = file => JSON.stringify([file.runId, file.key, file.version]);

    function showCurrent(focus = false) {
      list.hidden = !browsing;
      browseButton.setAttribute('aria-pressed', String(browsing));
      tabList.hidden = tabs.size === 0;
      download.hidden = browsing || !activeTab?.file;
      for (const tab of tabs.values()) {
        const current = tab === activeTab && !browsing;
        if (!current && !tab.body.hidden) pauseMedia(tab);
        tab.body.hidden = !current;
        if (tab.display) tab.display.hidden = !current;
        tab.button.setAttribute('aria-selected', String(current));
        tab.button.tabIndex = tab === activeTab ? 0 : -1;
        tab.close.tabIndex = tab === activeTab ? 0 : -1;
      }
      if (!browsing) {
        if (activeTab.file) {
          download.href = url(activeTab.file);
          download.download = activeTab.name;
        }
        if (!panel.hidden) {
          activeTab.item.scrollIntoView({block: 'nearest', inline: 'nearest'});
          if (focus) activeTab.button.focus({preventScroll: true});
        }
      } else if (focus) {
        browseButton.focus();
      }
    }

    function activate(tab, focus = true) {
      activeTab = tab;
      browsing = !tab;
      if (browsing) render();
      showCurrent(focus);
    }

    function pauseMedia(tab) {
      tab?.body.querySelector('audio.workbench-media, video.workbench-media')?.pause();
    }

    function removeTab(tab) {
      pauseMedia(tab);
      tab.request.abort();
      tab.display?.remove();
      tab.item.remove();
      tab.body.remove();
      tabs.delete(tab.key);
    }

    function closeTab(tab) {
      const ordered = [...tabs.values()];
      const index = ordered.indexOf(tab);
      removeTab(tab);
      if (tab === activeTab) {
        const next = ordered[index+1] || ordered[index-1] || null;
        activate(next);
      } else {
        showCurrent(true);
      }
    }

    function clearTabs() {
      for (const tab of tabs.values()) removeTab(tab);
      activeTab = null;
      browsing = true;
    }

    let restorePanel;
    function setOpen(open, focus = false) {
      if (panel.hidden === !open) return;
      if (open) restorePanel = onOpen();
      else {
        pauseMedia(activeTab);
        geometry.endDrag();
      }
      panel.hidden = !open;
      workspace.classList.toggle('artifact-panel-open', open);
      toggle.setAttribute('aria-expanded', String(open));
      const label = open ? '关闭任务侧栏' : '打开任务侧栏';
      toggle.title = label;
      toggle.setAttribute('aria-label', label);
      if (open) {
        geometry.align();
        render();
      } else {
        restorePanel?.();
        restorePanel = undefined;
      }
      if (focus) {
        if (open) showCurrent(true);
        else toggle.focus();
      }
    }

    toggle.onclick = () => setOpen(panel.hidden, true);
    closeButton.onclick = () => setOpen(false, true);
    browseButton.onclick = () => {
      browsing = !activeTab || !browsing;
      if (browsing) render();
      showCurrent(false);
    };
    panel.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.isComposing) {
        event.stopPropagation();
        setOpen(false, true);
      }
    });
    tabList.addEventListener('keydown', event => {
      const ordered = [...tabs.values()];
      const index = ordered.findIndex(tab => tab.button === event.target);
      if (index === -1) return;
      const next = {
        ArrowLeft: ordered.at(index-1),
        ArrowRight: ordered[(index+1) % ordered.length],
        Home: ordered[0],
        End: ordered.at(-1),
      };
      if (event.key === 'Delete') closeTab(ordered[index]);
      else if (Object.hasOwn(next, event.key)) activate(next[event.key]);
      else return;
      event.preventDefault();
    });

    function url(file) {
      return '/api/sessions/'+encodeURIComponent(session.id)+'/runs/'+encodeURIComponent(file.runId)
        +'/file?'+new URLSearchParams({path: file.path});
    }

    function openTab(key, name, title, file) {
      const item = element('div', 'artifact-tab-item');
      item.setAttribute('role', 'presentation');
      const tabButton = element('button', 'artifact-tab', name);
      const id = 'artifact-tab-'+ ++nextTabId;
      tabButton.type = 'button';
      tabButton.id = id;
      tabButton.title = title;
      tabButton.setAttribute('role', 'tab');
      tabButton.setAttribute('aria-controls', id+'-preview');
      const close = button('关闭 '+name, 'x');
      close.classList.add('artifact-tab-close');
      const body = element('div', 'artifact-preview-body', file ? '正在加载预览…' : '');
      body.id = id+'-preview';
      body.tabIndex = 0;
      body.setAttribute('role', 'tabpanel');
      body.setAttribute('aria-labelledby', id);
      const tab = {key, file, name, item, button: tabButton, close, body, request: new AbortController()};
      tabButton.onclick = () => activate(tab);
      close.onclick = () => closeTab(tab);
      item.append(tabButton, close);
      tabs.set(key, tab);
      tabList.append(item);
      panel.append(body);
      activate(tab);
      return tab;
    }

    function openPreview(file) {
      const key = tabKey(file);
      if (tabs.has(key)) {
        activate(tabs.get(key));
        return;
      }
      const title = file.workdir ? file.workdir.replace(/\/$/, '')+'/'+file.path : file.path;
      loadPreview(openTab(key, file.path.split('/').at(-1), title, file));
    }

    async function loadPreview(tab) {
      const {file, body, request} = tab;
      body.setAttribute('aria-busy', 'true');
      try {
        const assets = isHTML(tab.name) ? '&assets=1' : '';
        const response = await fetch(url(file)+'&preview=1'+assets, {signal: request.signal});
        if (!response.ok) {
          const data = await response.json().catch(() => null);
          throw new Error(data?.error || '无法预览此文件');
        }
        const {signal} = request;
        const content = await renderFile(response, tab.name, renderer, signal, true);
        if (!content || signal.aborted) return;
        const preview = element('div', 'workbench-preview');
        const display = element('button', 'workbench-view-switch');
        display.type = 'button';
        display.setAttribute('aria-controls', body.id);
        body.classList.add('artifact-file-viewer');
        body.replaceChildren(preview);
        mountPreview(content, {preview, viewer: body, display, signal,
          path: file.workdir && file.workdir.replace(/\/$/, '')+'/'+file.path,
          addReference: addReference && (reference => {
            const added = addReference(reference);
            if (added && matchMedia('(max-width: 1099px)').matches) setOpen(false);
            return added;
          })});
        if (!display.hidden) {
          tab.display = display;
          display.hidden = browsing || activeTab !== tab;
          download.before(display);
        }
      } catch (error) {
        if (!request.signal.aborted) body.textContent = error.message;
      } finally {
        body.removeAttribute('aria-busy');
      }
    }

    function render() {
      if (panel.hidden) return;
      showCurrent();
      if (!browsing) return;
      const {files, incomplete} = workspaceFiles(session);
      const focused = document.activeElement?.dataset.artifactKey;
      list.replaceChildren();
      const runs = changeRuns(session);
      if (runs.length) {
        changes.update(session, revealDiff, runs);
        if (revealDiff) history.open = runs.some(item => item.run.id === revealDiff);
        list.append(history);
      }
      revealDiff = undefined;
      if (!files.length) list.append(element('p', 'artifact-note', '本会话暂无任务文件。'));
      if (incomplete) list.append(element('p', 'artifact-note', '部分任务的文件记录不完整。'));
      for (const file of files) {
        const record = element('div', 'artifact-item');
        if (file.change !== 'deleted') {
          const row = element('button', 'artifact-row');
          row.type = 'button';
          row.dataset.artifactKey = file.key;
          row.onclick = () => openPreview(file);
          record.append(row);
        } else {
          record.append(element('div', 'artifact-row'));
        }
        const row = record.firstChild;
        row.title = file.workdir ? file.workdir+'/'+file.path : file.path;
        const glyph = element('span', 'artifact-glyph');
        glyph.innerHTML = icon('file');
        const label = element('span', 'artifact-label');
        label.append(element('span', 'artifact-path', file.path),
          element('small', 'artifact-size', file.size == null ? '' : formatSize(file.size)));
        row.append(glyph, label, element('span', 'artifact-state', statusLabels[file.change]));
        list.append(record);
        if (focused === file.key && !list.hidden) row.focus();
      }
    }

    ctx.onDispose(() => {
      geometry.dispose();
      setOpen(false);
      clearTabs();
      toggle.remove();
      panel.remove();
      divider.remove();
    });
    return {
      openApp(appId, name) {
        setOpen(true);
        const key = 'app:' + appId;
        let tab = tabs.get(key);
        if (tab) {
          if (tab.name !== name) {
            tab.name = tab.button.textContent = tab.button.title = name;
            tab.close.title = '关闭 ' + name;
            tab.close.setAttribute('aria-label', tab.close.title);
          }
          activate(tab, false);
        } else {
          tab = openTab(key, name, name);
          tab.body.classList.add('artifact-app-preview');
        }
        return {body: tab.body, panel, signal: tab.request.signal};
      },
      renderDelivery(answer, run, content) {
        const files = runFiles(run).filter(file => file.version && file.change !== 'deleted');
        const byPath = new Map(files.map(file => [file.path, file]));
        answer.innerHTML = renderer.render(content, (path, isLink) => {
          const file = byPath.get(resolveDeliveryPath(files, path, isLink));
          if (file) return {path: file.path, href: url(file)+'&preview=1'};
        });
        let links = [...answer.querySelectorAll('.artifact-link')];
        if (!links.length && files.length) {
          const list = element('ul', 'delivery-files');
          list.setAttribute('aria-label', '本次任务文件');
          links = files.map(file => {
            const item = element('li', '');
            const link = element('a', 'artifact-link', file.path.split('/').at(-1));
            link.dataset.artifactPath = file.path;
            link.href = url(file)+'&preview=1';
            item.append(link);
            list.append(item);
            return link;
          });
          answer.append(list);
        }
        for (const link of links) {
          const file = byPath.get(link.dataset.artifactPath);
          link.title = file.workdir ? file.workdir.replace(/\/$/, '')+'/'+file.path : file.path;
          link.setAttribute('aria-controls', panel.id);
          link.onclick = event => {
            if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            setOpen(true);
            openPreview(file);
          };
        }
      },
      update(current, force = false, revealRunId) {
        if (session === current && !force) return;
        if (session?.id !== current?.id) {
          clearTabs();
          history.open = false;
          revealDiff = undefined;
        }
        else {
          const runs = new Map(current?.runs?.map(run => [run.id, run]));
          for (const tab of tabs.values()) {
            if (!tab.file) continue;
            const run = runs.get(tab.file.runId);
            if (run && runFiles(run).some(file => tabKey(file) === tab.key)) continue;
            removeTab(tab);
            if (tab === activeTab) {
              activeTab = [...tabs.values()].at(-1) || null;
              browsing ||= !activeTab;
            }
          }
        }
        session = current;
        if (revealRunId) {
          browsing = true;
          revealDiff = revealRunId;
          history.open = false;
          list.scrollTop = 0;
          if (panel.hidden) return setOpen(true);
        }
        render();
      },
      close: () => setOpen(false),
    };
  }});
}
