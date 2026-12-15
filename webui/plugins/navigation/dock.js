import {bindRightPanel} from '../../core/right-panel.js';
import {element, iconButton} from '../workbench/dom.js';

// The dock owns layout only. Pages remain mounted while the user chats or previews a delivery.
export function createDock(workspace) {
  const dock = element('div', 'page-dock');
  dock.hidden = true;
  dock.id = 'page-dock';
  const divider = element('div', 'right-panel-divider');
  divider.tabIndex = 0;
  divider.setAttribute('role', 'separator');
  divider.setAttribute('aria-label', '调整功能页宽度');
  divider.setAttribute('aria-orientation', 'vertical');
  divider.setAttribute('aria-controls', dock.id);
  workspace.append(dock, divider);
  const toggle = iconButton('收起 Agent 对话', 'panel-left');
  toggle.classList.add('page-chat-toggle');
  toggle.setAttribute('aria-controls', 'conversation composer');
  let chatToolbar, geometry, closeExtras, current, collapsed = false, compact, mobileChat = false;

  function layout() {
    const next = workspace.clientWidth < 800 || innerWidth < 1100;
    if (next !== compact) {
      mobileChat = false;
      if (current) closeExtras?.();
    }
    compact = next;
    const expanded = compact ? mobileChat : !collapsed;
    // Keep one accessible control, even when the entire conversation is hidden.
    const host = current && !expanded
      ? current.chatHost?.() ?? current.panel.querySelector(':scope > header') ?? dock
      : chatToolbar;
    const moving = host && toggle.parentElement !== host;
    const restoreFocus = moving && document.activeElement === toggle;
    if (moving) host.prepend(toggle);
    toggle.hidden = !current;
    toggle.title = expanded ? '收起 Agent 对话' : '展开 Agent 对话';
    toggle.setAttribute('aria-label', toggle.title);
    toggle.setAttribute('aria-expanded', String(expanded));
    workspace.classList.toggle('page-split', !!current && !compact && expanded);
    workspace.classList.toggle('page-only', !!current && !expanded);
    workspace.classList.toggle('chat-only', !!current && compact && expanded);
    if (restoreFocus) toggle.focus({preventScroll: true});
  }
  const observer = new ResizeObserver(layout);
  observer.observe(workspace);
  window.addEventListener('resize', layout);
  function setChat(open) {
    if (!current) return;
    closeExtras?.();
    if (compact) mobileChat = open;
    else collapsed = !open;
    layout();
  }
  toggle.onclick = () => setChat(toggle.getAttribute('aria-expanded') !== 'true');
  return {container: dock, layout, revealPage: () => { if (compact) setChat(false); else closeExtras?.(); }, setChat, reveal: () => closeExtras?.(), attach(toolbar, close) {
    chatToolbar = toolbar;
    closeExtras = close;
    geometry = bindRightPanel(null, workspace, dock, divider, 'page');
    layout();
  }, show(entry) {
    dock.hidden = !entry;
    if (entry !== current) {
      current = entry;
      mobileChat = false;
      geometry?.endDrag();
      if (entry) closeExtras?.();
    }
    layout();
  }, dispose() {
    window.removeEventListener('resize', layout);
    observer.disconnect();
    geometry?.dispose();
    toggle.remove();
    divider.remove();
    dock.remove();
  }};
}
