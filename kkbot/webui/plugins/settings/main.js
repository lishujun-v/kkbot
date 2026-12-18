// Settings is a shell: feature plugins contribute their own sections.
export const name = 'settings';
export const inject = ['dom'];
export function apply(ctx) {
  const $ = ctx.get('dom').byId;
  const dialog = $('settings-dialog'), nav = $('settings-sections'), content = $('settings-content');
  const sections = new Map();
  let active;
  dialog.addEventListener('close', () => {
    if (!dialog.open) sections.get(active)?.onClose?.();
  });
  function select(id) {
    const section = sections.get(id);
    if (!section) return;
    if (id !== active) sections.get(active)?.onClose?.();
    active = id;
    for (const item of sections.values()) {
      item.panel.hidden = item !== section;
      item.button.setAttribute('aria-current', item === section ? 'page' : 'false');
    }
    section.onOpen?.();
  }
  function register({id, label, panel, onOpen, onClose}) {
    if (sections.has(id)) throw new Error(`Duplicate settings section: ${id}`);
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'settings-nav-item'; button.textContent = label;
    button.id = 'settings-nav-' + id;
    panel.id ||= 'settings-panel-' + id;
    button.setAttribute('aria-controls', panel.id);
    panel.setAttribute('aria-labelledby', button.id);
    button.onclick = () => select(id);
    panel.hidden = true; panel.classList.add('settings-section');
    nav.append(button); content.append(panel);
    sections.set(id, {button, panel, onOpen, onClose});
    return () => { button.remove(); panel.remove(); sections.delete(id); };
  }
  function open(id = 'general') {
    select(id);
    if (!dialog.open) dialog.showModal();
  }
  $('settings-open').onclick = () => open();
  $('settings-close').onclick = () => dialog.close();
  ctx.provide('settings.ui', {register, open, close: () => dialog.close(), get active() { return active; }});
}
