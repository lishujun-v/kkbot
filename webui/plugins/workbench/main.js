import {bindRightPanel} from '../../core/right-panel.js';
import {element, icon, iconButton} from './dom.js';
import {changesPane} from './changes.js';
import {fileBrowser} from './files.js';
import {terminalPane} from './terminal.js';
import {taskBoardPane} from '../task-board/main.js';

export const name = 'workbench';
export const inject = ['message.renderer'];

function launcher(tools, open) {
  const pane = element('section', 'workbench-pane workbench-home');
  const entries = element('div', 'workbench-launcher');
  pane.append(entries);
  for (const tool of tools) {
    const button = element('button', 'workbench-launcher-entry');
    button.type = 'button';
    button.innerHTML = icon(tool.glyph);
    button.append(element('span', '', tool.label));
    button.onclick = () => open(tool);
    entries.append(button);
  }
  return {pane};
}

export function apply(ctx) {
  const renderer = ctx.get('message.renderer');
  ctx.provide('workbench', {attach(toolbar, workspace, onOpen, addReference) {
    const toggle = iconButton('Workbench', 'workbench');
    toggle.classList.add('workbench-toggle');
    toggle.setAttribute('aria-controls', 'workbench');
    toggle.setAttribute('aria-expanded', 'false');
    toolbar.append(toggle);

    const panel = element('aside', 'right-panel workbench-panel');
    panel.id = 'workbench';
    panel.hidden = true;
    panel.setAttribute('aria-label', 'Workbench');
    const header = element('header', 'artifact-header');
    const tabList = element('div', 'artifact-tabs');
    tabList.setAttribute('role', 'tablist');
    tabList.setAttribute('aria-label', 'Workbench 标签页');
    const add = iconButton('新建 Workbench 标签页', 'plus');
    const close = iconButton('关闭 Workbench', 'x');
    header.append(tabList, add, close);

    const changesTool = {label: '改动', glyph: 'file', create: changesPane};
    const tools = [
      changesTool,
      {label: '文件系统', glyph: 'folder', create: () => fileBrowser(renderer, reference => {
        const added = addReference(reference);
        if (added && matchMedia('(max-width: 1099px)').matches) setOpen(false);
        return added;
      }), show: view => view.load()},
      {label: '终端', glyph: 'terminal', create: terminalPane, show: view => view.measure()},
      {label: '任务看板', glyph: 'checklist', create: taskBoardPane, show: view => view.load()},
    ];
    const home = {label: '首页', glyph: 'workbench', create: () => launcher(tools, openTool)};
    const tabs = [];
    let active, nextId = 0, workdir = '', session;

    panel.append(header);
    const divider = element('div', 'right-panel-divider');
    divider.tabIndex = 0;
    divider.setAttribute('role', 'separator');
    divider.setAttribute('aria-label', '调整 Workbench 宽度');
    divider.setAttribute('aria-orientation', 'vertical');
    divider.setAttribute('aria-controls', panel.id);
    workspace.append(panel, divider);
    const geometry = bindRightPanel(toolbar, workspace, panel, divider, 'workbench');

    function revealTab(tab) {
      const strip = tabList.getBoundingClientRect();
      const item = tab.item.getBoundingClientRect();
      if (item.left < strip.left) tabList.scrollLeft += item.left - strip.left;
      else if (item.right > strip.right) tabList.scrollLeft += item.right - strip.right;
    }

    function select(tab, focus = false) {
      active = tab;
      for (const item of tabs) {
        const selected = item === tab;
        item.button.setAttribute('aria-selected', String(selected));
        item.button.tabIndex = selected ? 0 : -1;
        item.close.tabIndex = selected ? 0 : -1;
        item.view.pane.hidden = !selected;
      }
      if (!panel.hidden) {
        tab.tool.show?.(tab.view);
        revealTab(tab);
        if (focus) tab.button.focus({preventScroll: true});
      }
    }

    function newTab(tool, focus) {
      const view = tool.create();
      view.setWorkdir?.(workdir);
      if (tool === changesTool) view.update(session);
      view.pane.id = 'workbench-pane-'+(++nextId);
      view.pane.setAttribute('role', 'tabpanel');
      const item = element('div', 'artifact-tab-item');
      item.setAttribute('role', 'presentation');
      const button = element('button', 'artifact-tab workbench-tab');
      button.type = 'button';
      button.id = view.pane.id+'-tab';
      button.setAttribute('role', 'tab');
      button.setAttribute('aria-controls', view.pane.id);
      button.innerHTML = icon(tool.glyph);
      button.append(element('span', '', tool.label));
      view.pane.setAttribute('aria-labelledby', button.id);
      const closeTab = iconButton('关闭'+tool.label+'标签页', 'x');
      closeTab.classList.add('artifact-tab-close');
      const tab = {tool, view, item, button, close: closeTab};
      button.onclick = () => select(tab);
      closeTab.onclick = () => removeTab(tab);
      item.append(button, closeTab);
      tabs.push(tab);
      tabList.append(item);
      panel.append(view.pane);
      select(tab, focus);
    }

    function openTool(tool) {
      const existing = tabs.find(tab => tab.tool === tool);
      if (existing) select(existing, true);
      else newTab(tool, true);
    }

    function disposeTab(tab) {
      tab.view.dispose?.();
      tab.item.remove();
      tab.view.pane.remove();
    }

    function removeTab(tab) {
      const index = tabs.indexOf(tab);
      tabs.splice(index, 1);
      disposeTab(tab);
      if (!tabs.length) newTab(home, true);
      else select(tab === active ? (tabs[index] ?? tabs[index-1]) : active, true);
    }

    tabList.onkeydown = event => {
      const index = tabs.findIndex(tab => tab.button === event.target);
      if (index === -1) return;
      const destinations = {ArrowLeft: (index - 1 + tabs.length) % tabs.length,
        ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1};
      if (event.key === 'Delete') removeTab(tabs[index]);
      else if (Object.hasOwn(destinations, event.key)) select(tabs[destinations[event.key]], true);
      else return;
      event.preventDefault();
    };

    function setOpen(value, focus = false) {
      if (value === !panel.hidden) return;
      if (value) onOpen();
      else geometry.endDrag();
      panel.hidden = !value;
      workspace.classList.toggle('workbench-open', value);
      toggle.setAttribute('aria-expanded', String(value));
      if (value) {
        geometry.align();
        if (active) select(active, focus);
        else newTab(home, focus);
      } else if (focus) toggle.focus();
    }

    toggle.onclick = () => setOpen(panel.hidden, true);
    add.onclick = () => newTab(home, true);
    close.onclick = () => setOpen(false, true);
    panel.onkeydown = event => {
      if (event.key === 'Escape' && !event.target.closest('.xterm')) setOpen(false, true);
    };
    ctx.onDispose(() => {
      setOpen(false);
      geometry.dispose();
      for (const tab of tabs) disposeTab(tab);
      panel.remove();
      divider.remove();
      toggle.remove();
    });
    return {close: () => setOpen(false), updateChanges(current, revealRunId) {
      session = current;
      let tab = tabs.find(item => item.tool === changesTool);
      if (revealRunId && !tab) {
        newTab(changesTool, false);
        tab = active;
      }
      tab?.view.update(session, revealRunId);
      if (revealRunId) {
        select(tab);
        setOpen(true);
      }
    }, setWorkdir(path) {
      if (workdir === path) return;
      workdir = path;
      for (const tab of tabs) tab.view.setWorkdir?.(workdir);
      if (!panel.hidden && active) active.tool.show?.(active.view);
    }};
  }});
}
