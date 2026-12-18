/** Reusable, non-modal panels hosted inside an existing workspace. */
export const name = 'floating-panel';
export const inject = [];

export function apply(ctx) {
  const panels = new Set();
  function create({host, title, onClose}) {
    const panel = document.createElement('section');
    panel.className = 'floating-panel'; panel.hidden = true;
    panel.setAttribute('role', 'region'); panel.setAttribute('aria-label', title);
    const header = document.createElement('header'); header.className = 'floating-panel-header';
    const heading = document.createElement('strong'); heading.textContent = title;
    const close = document.createElement('button'); close.type = 'button'; close.className = 'floating-panel-close';
    close.setAttribute('aria-label', '关闭' + title); close.title = '关闭';
    close.innerHTML = '<svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#x"></use></svg>';
    const content = document.createElement('div'); content.className = 'floating-panel-content';
    const resize = document.createElement('div'); resize.className = 'floating-panel-resize';
    resize.setAttribute('role', 'separator'); resize.setAttribute('aria-label', '调整浮窗大小'); resize.tabIndex = 0;
    header.append(heading, close); panel.append(header, content, resize); host.append(panel);
    let positioned = false, interaction = null;
    function constrain() {
      if (panel.hidden) return;
      const w = host.clientWidth, h = host.clientHeight;
      if (!w || !h) return;
      const width = Math.min(panel.offsetWidth, Math.max(0, w - 16));
      const height = Math.min(panel.offsetHeight, Math.max(0, h - 16));
      panel.style.width = width + 'px'; panel.style.height = height + 'px';
      const left = parseFloat(panel.style.left) || 0, top = parseFloat(panel.style.top) || 0;
      panel.style.left = Math.max(0, Math.min(left, w - width)) + 'px';
      panel.style.top = Math.max(0, Math.min(top, h - height)) + 'px';
    }
    function show() {
      panel.hidden = false;
      if (!positioned) {
        panel.style.left = Math.max(8, host.clientWidth - panel.offsetWidth - 24) + 'px';
        panel.style.top = '64px'; positioned = true;
      }
      constrain();
    }
    function hide() { panel.hidden = true; }
    close.onclick = () => { hide(); onClose?.(); };
    function begin(event, mode) {
      if (event.button !== 0 || (mode === 'move' && event.target.closest('button'))) return;
      event.preventDefault();
      interaction = {mode, x:event.clientX, y:event.clientY, left:panel.offsetLeft, top:panel.offsetTop, width:panel.offsetWidth, height:panel.offsetHeight};
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    function move(event) {
      if (!interaction) return;
      const dx = event.clientX - interaction.x, dy = event.clientY - interaction.y;
      if (interaction.mode === 'move') { panel.style.left = interaction.left + dx + 'px'; panel.style.top = interaction.top + dy + 'px'; }
      else { panel.style.width = Math.max(220, interaction.width + dx) + 'px'; panel.style.height = Math.max(140, interaction.height + dy) + 'px'; }
      constrain();
    }
    for (const [target, mode] of [[header,'move'], [resize,'resize']]) {
      target.addEventListener('pointerdown', event => begin(event, mode));
      target.addEventListener('pointermove', move);
      target.addEventListener('pointerup', () => { interaction = null; });
      target.addEventListener('pointercancel', () => { interaction = null; });
    }
    resize.addEventListener('keydown', event => {
      const delta = {ArrowLeft:[-20,0], ArrowRight:[20,0], ArrowUp:[0,-20], ArrowDown:[0,20]}[event.key];
      if (!delta) return;
      event.preventDefault(); panel.style.width = Math.max(220, panel.offsetWidth + delta[0]) + 'px';
      panel.style.height = Math.max(140, panel.offsetHeight + delta[1]) + 'px'; constrain();
    });
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(constrain) : null;
    observer?.observe(host);
    const destroy = () => { observer?.disconnect(); panel.remove(); panels.delete(destroy); };
    panels.add(destroy);
    return {element:panel, content, show, hide, destroy, get visible() { return !panel.hidden; }};
  }
  ctx.provide('floating.panel', {create});
  ctx.onDispose(() => { for (const destroy of [...panels]) destroy(); });
}
