// Sandboxed gallery apps expose only rendered navigation and project labels on request.
(() => {
  if (window === parent) return;
  window.addEventListener('message', event => {
    const port = event.ports[0];
    if (event.source !== parent || event.origin !== location.origin ||
        event.data !== 'kkapps.view.v1' || !port) return;
    const labels = new Set();
    const selector = 'h1,h2,h3,[role=heading],[aria-current=true],[aria-current=page],[aria-selected=true],button,[role=status]';
    const excluded = '[hidden],[aria-hidden=true],[contenteditable],[data-private],input,textarea,select';
    for (const item of document.querySelectorAll(selector)) {
      if (item.closest(excluded) || item.querySelector(excluded) ||
          !item.getClientRects().length || getComputedStyle(item).visibility !== 'visible') continue;
      const value = item.innerText?.trim().slice(0, 120);
      if (value) labels.add(value);
      if (labels.size === 24) break;
    }
    port.postMessage([document.title.slice(0, 120), ...labels].filter(Boolean).join('\n'));
    port.close();
  });
})();
