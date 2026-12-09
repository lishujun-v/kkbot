const minWidth = 200;
const defaultWidth = 252;
const snapWidth = 112;

export function setupSidebar(byId) {
  const sidebar = byId('sidebar');
  const shell = byId('sidebar-shell');
  const divider = byId('sidebar-resize');
  const toggle = byId('sidebar-toggle');
  const scrim = byId('sidebar-scrim');
  const app = shell.parentElement;
  const narrow = matchMedia('(max-width: 800px)');
  const listeners = new AbortController();
  const options = {signal: listeners.signal};
  const widthKey = 'kkbot.sidebar.width';
  const collapsedKey = 'kkbot.sidebar.collapsed';

  function stored(key, value) {
    try {
      if (value === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, String(value));
    } catch {}
    return null;
  }

  const maxWidth = () => Math.max(minWidth, Math.min(480, app.clientWidth - 464));
  const clampWidth = width => Math.min(maxWidth(), Math.max(minWidth, Math.round(width)));
  const savedWidth = Number(stored(widthKey));
  let preferred = savedWidth >= minWidth && savedWidth <= 480 ? savedWidth : defaultWidth;
  let collapsed = stored(collapsedKey) === 'true';
  let drawer = false;
  let available = true;
  let drag, frame;

  function paint(width) {
    const value = Math.round(width);
    shell.style.setProperty('--sidebar-width', value + 'px');
    shell.style.setProperty('--sidebar-reveal', Math.min(1, value / minWidth));
    divider.setAttribute('aria-valuenow', String(value));
    divider.setAttribute('aria-valuetext', value ? value + ' 像素' : '已收起');
  }

  function update() {
    const open = available && (narrow.matches ? drawer : !collapsed);
    if (!open && sidebar.contains(document.activeElement)) toggle.focus();
    sidebar.inert = !open;
    app.classList.toggle('sidebar-collapsed', collapsed);
    app.classList.toggle('sidebar-drawer-open', open && narrow.matches);
    toggle.setAttribute('aria-expanded', String(open));
    const label = open ? '收起会话栏' : '展开会话栏';
    toggle.setAttribute('aria-label', label);
    toggle.title = label;
    divider.setAttribute('aria-valuemin', '0');
    divider.setAttribute('aria-valuemax', String(maxWidth()));
    paint(collapsed ? 0 : clampWidth(preferred));
  }

  function setWidth(width) {
    collapsed = width === 0;
    if (!collapsed) {
      preferred = clampWidth(width);
      stored(widthKey, preferred);
    }
    stored(collapsedKey, collapsed);
    update();
  }

  function closeDrawer() {
    if (!drawer) return;
    drawer = false;
    update();
  }

  toggle.addEventListener('click', () => {
    if (!narrow.matches) return setWidth(collapsed ? preferred : 0);
    drawer = !drawer;
    update();
  }, options);
  scrim.addEventListener('click', closeDrawer, options);

  divider.addEventListener('pointerdown', event => {
    if (drag || event.button !== 0) return;
    const width = shell.getBoundingClientRect().width;
    drag = {id: event.pointerId, start: event.clientX, width, next: width, limit: maxWidth()};
    divider.setPointerCapture(event.pointerId);
    divider.focus({preventScroll: true});
    app.classList.add('sidebar-resizing');
    paint(width);
    event.preventDefault();
  }, options);

  divider.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId) return;
    drag.next = Math.max(0, Math.min(drag.limit, drag.width + event.clientX - drag.start));
    if (!frame) frame = requestAnimationFrame(() => {
      frame = null;
      paint(drag.next);
    });
  }, options);

  function endDrag(event) {
    if (drag?.id !== event.pointerId) return;
    const {id, start, width} = drag;
    cancelAnimationFrame(frame);
    frame = drag = null;
    app.classList.remove('sidebar-resizing');
    if (divider.hasPointerCapture(id)) divider.releasePointerCapture(id);
    if (event.type === 'pointerup' && Math.abs(event.clientX - start) > 3) {
      const finalWidth = width + event.clientX - start;
      setWidth(finalWidth < snapWidth ? 0 : finalWidth);
    } else update();
  }
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    divider.addEventListener(type, endDrag, options);
  }
  divider.addEventListener('dblclick', () => setWidth(collapsed ? preferred : 0), options);
  divider.addEventListener('keydown', event => {
    const width = clampWidth(preferred);
    const step = event.shiftKey ? 48 : 16;
    const widths = {Home: 0, End: maxWidth(), Enter: collapsed ? width : 0,
      ArrowLeft: collapsed || width <= minWidth ? 0 : width - step,
      ArrowRight: collapsed ? minWidth : width + step};
    if (!Object.hasOwn(widths, event.key)) return;
    event.preventDefault();
    setWidth(widths[event.key]);
  }, options);
  window.addEventListener('resize', () => { if (!drag) update(); }, options);
  narrow.addEventListener('change', () => {
    if (drag) endDrag({type: 'pointercancel', pointerId: drag.id});
    drawer = false;
    update();
  }, options);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && drawer && !document.querySelector('dialog[open]')) closeDrawer();
  }, options);

  update();
  return {closeDrawer, setAvailable(value, fallback) {
    if (value === available) return;
    available = value;
    if (!value) {
      if (shell.contains(document.activeElement) || document.activeElement === toggle) {
        fallback?.focus({preventScroll: true});
      }
      if (drag) endDrag({type: 'pointercancel', pointerId: drag.id});
      drawer = false;
    }
    shell.hidden = toggle.hidden = !value;
    update();
  }, dispose() {
    if (drag) endDrag({type: 'pointercancel', pointerId: drag.id});
    listeners.abort();
  }};
}
