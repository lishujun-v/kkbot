// Shared divider behavior; each panel retains its own preferred width.
export function bindRightPanel(toolbar, workspace, panel, divider, name) {
  function widthLimits() {
    const style = getComputedStyle(workspace);
    const min = parseFloat(style.getPropertyValue('--right-panel-min-width'));
    const chatMin = parseFloat(style.getPropertyValue('--right-panel-chat-min-width'));
    return {min, max: Math.max(min, workspace.clientWidth - chatMin)};
  }

  function updateDivider() {
    if (!divider.getClientRects().length) return;
    const {min, max} = widthLimits();
    divider.setAttribute('aria-valuemin', String(min));
    divider.setAttribute('aria-valuemax', String(max));
    divider.setAttribute('aria-valuenow', String(Math.round(panel.offsetWidth)));
  }

  function resizeTo(width) {
    const {min, max} = widthLimits();
    workspace.style.setProperty(`--${name}-preferred-width`, Math.min(max, Math.max(min, width))+'px');
    updateDivider();
  }

  let drag = null;
  divider.onpointerdown = event => {
    if (event.button !== 0 || drag) return;
    drag = {id: event.pointerId, x: event.clientX, width: panel.getBoundingClientRect().width};
    divider.focus({preventScroll: true});
    divider.setPointerCapture(drag.id);
    workspace.classList.add('right-panel-resizing');
    event.preventDefault();
  };
  divider.onpointermove = event => {
    if (drag?.id === event.pointerId) resizeTo(drag.width + drag.x - event.clientX);
  };
  divider.onpointerup = event => {
    if (drag?.id !== event.pointerId) return;
    resizeTo(drag.width + drag.x - event.clientX);
    endDrag();
  };
  function endDrag() {
    if (!drag) return;
    const {id} = drag;
    drag = null;
    if (divider.hasPointerCapture(id)) divider.releasePointerCapture(id);
    workspace.classList.remove('right-panel-resizing');
  }
  divider.onpointercancel = divider.onlostpointercapture = event => {
    if (drag?.id === event.pointerId) endDrag();
  };
  divider.onkeydown = event => {
    const {min, max} = widthLimits();
    const step = event.shiftKey ? 64 : 16;
    const widths = {ArrowLeft: panel.offsetWidth + step, ArrowRight: panel.offsetWidth - step, Home: min, End: max};
    if (!Object.hasOwn(widths, event.key)) return;
    event.preventDefault();
    resizeTo(widths[event.key]);
  };

  const alignPanel = () => {
    if (toolbar) {
      const top = toolbar.getBoundingClientRect().bottom - workspace.getBoundingClientRect().top;
      workspace.style.setProperty(`--${name}-top`, top+'px');
    }
    updateDivider();
  };
  const alignment = new ResizeObserver(alignPanel);
  if (toolbar) alignment.observe(toolbar);
  alignment.observe(workspace);
  alignment.observe(panel);
  const mobileHeader = workspace.querySelector('.mobile-header');
  if (mobileHeader) alignment.observe(mobileHeader);

  return {align: alignPanel, endDrag, dispose() {
    endDrag();
    alignment.disconnect();
    workspace.style.removeProperty(`--${name}-top`);
    workspace.style.removeProperty(`--${name}-preferred-width`);
  }};
}
