import {bindRightPanel} from '../../core/right-panel.js';
import {element, icon, iconButton} from './dom.js';
import {workspaceProjects} from './projects.js';

export const name = 'workbench';
export const inject = ['message.renderer', 'navigation.ui'];

export function apply(ctx) {
  const renderer = ctx.get('message.renderer');
  const navigation = ctx.get('navigation.ui');
  ctx.provide('workbench', {attach(toolbar, workspace, onOpen, addReference) {
    const panel = element('aside', 'right-panel workbench-panel');
    panel.id = 'workbench';
    panel.hidden = true;
    panel.setAttribute('aria-label', '工作空间');
    const header = element('header', 'artifact-header');
    const tabList = element('div', 'artifact-tabs');
    tabList.setAttribute('role', 'tablist');
    tabList.setAttribute('aria-label', '工作空间工具');
    const dismiss = iconButton('关闭工作空间', 'x');
    const newTab = iconButton('新建标签页', 'plus');
    newTab.classList.add('workbench-new-tab');
    header.append(tabList, newTab, dismiss);
    panel.append(header);
    const divider = element('div', 'right-panel-divider');
    divider.tabIndex = 0;
    divider.setAttribute('role', 'separator');
    divider.setAttribute('aria-label', '调整工作空间宽度');
    divider.setAttribute('aria-orientation', 'vertical');
    divider.setAttribute('aria-controls', panel.id);
    workspace.append(panel, divider);
    const geometry = bindRightPanel(toolbar, workspace, panel, divider, 'workbench');
    const projects = workspaceProjects(renderer, reference => {
      const added = addReference(reference);
      if (added && matchMedia('(max-width: 1099px)').matches) close();
      return added;
    });
    const tabs = [];
    const home = {id: 'home', label: '工作空间首页', glyph: 'house'};
    let active = home, workdir = '', disposed = false;

    function activate(tab) {
      active = tab;
      for (const item of tabs) {
        item.button.setAttribute('aria-selected', String(item === active));
        item.button.tabIndex = item === active ? 0 : -1;
        item.pane.hidden = item !== active;
      }
      tab.item.scrollIntoView({block: 'nearest', inline: 'nearest'});
      tab.view?.load?.();
      tab.view?.measure?.();
    }

    async function mount(tab) {
      tab.pane.textContent = '正在加载…';
      try {
        const view = await tab.create();
        if (disposed || !tabs.includes(tab)) {
          view.dispose?.();
          return;
        }
        view.setWorkdir?.(workdir);
        tab.view = view;
        view.pane.id = tab.pane.id;
        view.pane.setAttribute('role', 'tabpanel');
        view.pane.setAttribute('aria-labelledby', tab.button.id);
        view.pane.hidden = tab !== active;
        tab.pane.replaceWith(view.pane);
        tab.pane = view.pane;
        if (active === tab && !panel.hidden) activate(tab);
      } catch {
        if (disposed || !tabs.includes(tab)) return;
        const retry = element('button', 'workbench-view-switch', '加载失败，点击重试');
        retry.onclick = () => mount(tab);
        tab.pane.replaceChildren(retry);
      }
    }

    function addTab(tab, index = tabs.length) {
      const next = tabs[index];
      tabs.splice(index, 0, tab);
      const button = tab.button = element('button', 'artifact-tab workbench-tab');
      button.type = 'button';
      button.id = 'workspace-tab-' + tab.id;
      button.setAttribute('role', 'tab');
      button.setAttribute('aria-controls', 'workspace-pane-' + tab.id);
      button.innerHTML = icon(tab.glyph);
      if (tab === home) {
        button.title = tab.label;
        button.setAttribute('aria-label', tab.label);
      } else button.append(element('span', '', tab.label));
      button.onclick = () => activate(tab);
      button.onkeydown = event => {
        const i = tabs.indexOf(tab);
        const index = {ArrowLeft: (i + tabs.length - 1) % tabs.length, ArrowRight: (i + 1) % tabs.length,
          Home: 0, End: tabs.length - 1}[event.key];
        if (index === undefined) return;
        event.preventDefault();
        activate(tabs[index]);
        active.button.focus();
      };
      const remove = iconButton('关闭' + tab.label, 'x');
      remove.classList.add('artifact-tab-close');
      remove.onclick = () => closeTab(tab);
      tab.item = element('div', 'artifact-tab-item');
      tab.item.append(button, remove);
      tabList.insertBefore(tab.item, next?.item ?? null);
      const pane = tab.pane = element('section', 'workbench-pane workbench-launcher');
      pane.id = button.getAttribute('aria-controls');
      pane.setAttribute('role', 'tabpanel');
      pane.setAttribute('aria-labelledby', button.id);
      panel.append(pane);
    }

    function removeTab(tab) {
      const index = tabs.indexOf(tab);
      tabs.splice(index, 1);
      tab.view?.dispose?.();
      tab.item.remove();
      tab.pane.remove();
      return index;
    }

    async function closeTab(tab) {
      if (tab.closing) return;
      tab.closing = true;
      try {
        if (tab.view?.beforeClose && !await tab.view.beforeClose()) return;
        if (disposed || !tabs.includes(tab)) return;
        const position = removeTab(tab);
        if (!tabs.length) {
          launcher(home);
          activate(home);
          if (tab === home) return close();
        } else if (active === tab) {
          activate(tabs[position] || tabs[position - 1]);
        }
        if (!panel.hidden) active.button.focus({preventScroll: true});
      } finally {
        tab.closing = false;
      }
    }

    function launcher(tab) {
      addTab(tab, tab === home ? 0 : tabs.length);
      const grid = element('div', 'workbench-projects');
      tab.pane.append(grid);
      for (const project of projects) {
        const tile = element('button', 'workbench-project');
        tile.type = 'button';
        tile.innerHTML = '<svg aria-hidden="true"><use href="/assets/workspace.svg#' + project.id + '"></use></svg>';
        tile.append(element('span', '', project.label));
        tile.onclick = () => {
          const index = tab.blank ? removeTab(tab) : tabs.length;
          let target = tabs.find(item => item.id === project.id);
          if (!target) {
            target = {...project};
            addTab(target, index);
            mount(target);
          }
          activate(target);
          target.button.focus({preventScroll: true});
        };
        grid.append(tile);
      }
    }

    launcher(home);
    let nextId = 0;
    newTab.onclick = () => {
      const tab = {id: 'new-' + ++nextId, label: '新标签页', glyph: 'house', blank: true};
      launcher(tab);
      activate(tab);
      tab.button.focus({preventScroll: true});
    };
    function close() {
      if (!panel.hidden) navigation.open('home');
    }
    dismiss.onclick = close;
    panel.onkeydown = event => {
      if (event.key === 'Escape' && !event.isComposing && !event.target.closest('.xterm')) close();
    };
    let entered = false;
    function show(visible) {
      panel.hidden = !visible;
      workspace.classList.toggle('workbench-open', visible);
      if (visible) {
        geometry.align();
        activate(active);
      } else geometry.endDrag();
    }
    const unregister = navigation.register({
      id: 'workspace', label: '工作空间', icon: 'layers', order: 5, withChat: true,
      enter() {
        onOpen();
        if (!tabs.includes(home)) launcher(home);
        active = home;
        entered = true;
        show(true);
      },
      leave() {
        entered = false;
        show(false);
      },
    });
    ctx.onDispose(() => {
      disposed = true;
      unregister();
      geometry.dispose();
      for (const tab of tabs) tab.view?.dispose?.();
      panel.remove();
      divider.remove();
    });
    return {close, cover() {
      if (!entered) return;
      show(false);
      return () => { if (entered) show(true); };
    }, filesChanged(event) {
      for (const tab of tabs) tab.view?.filesChanged?.(event);
    }, context(path) {
      if (!entered || path !== workdir) return;
      return {tool: active.blank ? home.id : active.id, ...active.view?.context?.()};
    }, setWorkdir(path) {
      if (workdir === path) return;
      workdir = path;
      for (const tab of tabs) tab.view?.setWorkdir?.(workdir);
      if (!panel.hidden) activate(active);
    }};
  }});
}
