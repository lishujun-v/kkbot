// Keep complete turns together. Heights vary with Markdown, tool disclosures and width.
const threshold = 32;
const estimate = 240;

export function visibleRange(offsets, top, height, follow) {
  const count = offsets.length - 1;
  if (count <= threshold) return [0, count];
  const lowerBound = y => {
    let low = 0, high = count;
    while (low < high) {
      const mid = (low + high) >>> 1;
      if (offsets[mid] < y) low = mid + 1;
      else high = mid;
    }
    return low;
  };
  const bottom = follow ? offsets[count] : top + height;
  const margin = Math.max(height, 800);
  return [Math.max(0, lowerBound(bottom - height - margin) - 2), lowerBound(bottom + margin)];
}

export function turnList(scroller, container, refresh, release) {
  const heights = new WeakMap();
  const mounted = new Map();
  let offsets = [0], runs = [], start = 0, end = 0, frame, virtual = false;
  const visible = () => virtual && container.parentNode === scroller && scroller.clientHeight > 0;
  function schedule() {
    if (!visible() || frame) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      if (!visible()) return;
      const range = visibleRange(offsets, scroller.scrollTop, scroller.clientHeight, false);
      if (start !== range[0] || end !== range[1]) refresh();
    });
  }
  function measure() {
    if (!visible()) return;
    let changed = false, adjustment = 0;
    const top = scroller.scrollTop;
    for (let i = start; i < end; i++) {
      const height = mounted.get(runs[i]).box.getBoundingClientRect().height;
      const delta = height - (heights.get(runs[i]) ?? estimate);
      if (!height || !delta) continue;
      if (offsets[i + 1] <= top) adjustment += delta;
      heights.set(runs[i], height);
      changed = true;
    }
    if (changed) {
      rebuild();
      if (adjustment) scroller.scrollTop = top + adjustment;
    }
    schedule();
  }
  function rebuild() {
    offsets = [0];
    for (const run of runs) offsets.push(offsets.at(-1) + (heights.get(run) ?? estimate));
  }
  const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null;
  scroller.addEventListener('scroll', schedule, {passive: true});

  function update(next, follow, processing, create) {
    const windowed = next.length > threshold;
    if (next !== runs || next.length !== offsets.length - 1) {
      runs = next;
      rebuild();
    }
    const range = visibleRange(offsets, scroller.scrollTop, scroller.clientHeight, follow);
    const keep = new Set(runs.slice(...range));
    for (const [run, turn] of mounted) {
      if (keep.has(run) && turn.finished && windowed === virtual) {
        if (turn.retry) turn.retry.disabled = processing;
        continue;
      }
      release(run);
      if (turn.box) observer?.unobserve(turn.box);
      for (const node of turn.nodes) node.remove();
      mounted.delete(run);
    }
    if (!mounted.size) container.replaceChildren();
    [start, end] = range;
    if (virtual !== windowed) {
      virtual = windowed;
      if (virtual) observer?.observe(scroller);
      else observer?.disconnect();
      container.style.overflowAnchor = virtual ? 'none' : '';
    }
    container.style.paddingTop = virtual ? offsets[start] + 'px' : '';
    container.style.paddingBottom = virtual ? offsets.at(-1) - offsets[end] + 'px' : '';
    for (let i = start; i < end; i++) {
      const run = runs[i];
      if (mounted.has(run)) continue;
      const turn = create(run);
      turn.finished = !['queued', 'running'].includes(run.status);
      mounted.set(run, turn);
      if (virtual) {
        const box = document.createElement('section');
        box.style.display = 'flow-root';
        box.append(...turn.nodes);
        turn.nodes = [box];
        turn.box = box;
        container.insertBefore(box, container.children[i - start] ?? null);
        observer?.observe(box);
      } else {
        const before = container.children[i * 2];
        if (before) before.before(...turn.nodes);
        else container.append(...turn.nodes);
      }
    }
  }
  return {update, forEach: callback => mounted.forEach(callback), dispose() {
    if (frame) cancelAnimationFrame(frame);
    observer?.disconnect();
    scroller.removeEventListener('scroll', schedule);
    mounted.clear();
  }};
}
