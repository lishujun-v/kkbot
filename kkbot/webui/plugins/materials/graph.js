const palette = ['#83c6ff', '#a49bd5', '#81bdab', '#daa685', '#c692b5'];
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function random(seed) {
  const fraction = Math.sin(seed * 17.734) * 43758.5453;
  return fraction - Math.floor(fraction);
}

function layout(entries, edges, focus) {
  const groups = [...new Set(entries.map(entry => entry.category))].sort();
  const active = entries.find(entry => entry.id === focus)?.category;
  if (active !== undefined) groups.unshift(...groups.splice(groups.indexOf(active), 1));
  const outgoing = [...new Set(edges.filter(edge => edge.source_id === focus)
    .sort((a, b) => a.id - b.id).map(edge => edge.target_id))];
  const points = new Map(entries.map(entry => {
    const group = groups.indexOf(entry.category);
    const anchors = [[-170, 0], [210, -170], [-215, 180]];
    const [centerX, centerY] = anchors[group] ?? [Math.cos(group * 2.4) * 180, Math.sin(group * 2.4) * 180];
    const spread = groups.length === 1 ? 170 : 87;
    const next = outgoing.indexOf(entry.id);
    const angle = outgoing.length > 1 ? (next / (outgoing.length - 1) - .5) * 1.24 : 0;
    let x = (random(entry.id * 3) - .5) * spread * 2 + centerX;
    let y = (random(entry.id * 3 + 1) - .5) * spread * 2 + centerY;
    const z = (random(entry.id * 3 + 2) - .5) * 205;
    if (next !== -1) {
      x = Math.cos(angle) * 233;
      y = Math.sin(angle) * 235;
    }
    if (entry.id === focus) x = y = 0;
    return [entry.id, {
      x, y, z: entry.id === focus ? 0 : z,
      targetX: x, targetY: y, pinned: entry.id === focus || next !== -1,
      color: palette[group % palette.length],
    }];
  }));
  const positions = [...points.values()];
  for (let step = 0; step < 70; step++) {
    for (const [i, a] of positions.entries()) {
      for (let j = i + 1; j < positions.length; j++) {
        const b = positions[j];
        const dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
        const distance = Math.hypot(dx, dy, dz) || 1;
        const strength = Math.min(0.22, 1400 / distance ** 3);
        a.x += dx * strength; a.y += dy * strength; a.z += dz * strength;
        b.x -= dx * strength; b.y -= dy * strength; b.z -= dz * strength;
      }
    }
    for (const edge of edges) {
      const a = points.get(edge.source_id), b = points.get(edge.target_id);
      const dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
      const distance = Math.hypot(dx, dy, dz) || 1;
      const length = a.color === b.color ? 84 : 158;
      const strength = .014 * (distance - length) / distance;
      a.x -= dx * strength; a.y -= dy * strength; a.z -= dz * strength;
      b.x += dx * strength; b.y += dy * strength; b.z += dz * strength;
    }
    for (const point of positions) {
      const pull = point.pinned ? .24 : .065;
      point.x += (point.targetX - point.x) * pull;
      point.y += (point.targetY - point.y) * pull;
      point.z *= .995;
    }
  }
  return points;
}

export function createGraph(canvas, onSelect, title) {
  const ctx = canvas.getContext('2d');
  const events = new AbortController();
  const initial = {yaw: 0, pitch: 0, zoom: 1, x: 0, y: 0};
  const camera = {...initial};
  let points = new Map(), entries = [], edges = [], selected, dragging, frame = 0;
  let projected = [];

  function requestDraw() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function rotate(x, y, z) {
    const cy = Math.cos(camera.yaw), sy = Math.sin(camera.yaw);
    const cx = Math.cos(camera.pitch), sx = Math.sin(camera.pitch);
    const depth = -x * sy + z * cy;
    return {x: x * cy + z * sy, y: y * cx - depth * sx, z: y * sx + depth * cx};
  }

  function draw() {
    frame = 0;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!ctx || !width || !height) return;
    const ratio = Math.min(devicePixelRatio, 2);
    const pixelsWide = Math.round(width * ratio), pixelsHigh = Math.round(height * ratio);
    if (canvas.width !== pixelsWide || canvas.height !== pixelsHigh) {
      canvas.width = pixelsWide; canvas.height = pixelsHigh;
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const scale = Math.min(width / 920, height / 830) * camera.zoom;
    const styles = getComputedStyle(canvas);
    const font = styles.fontFamily;
    const text = styles.getPropertyValue('--app-text').trim();
    const backdrop = styles.getPropertyValue('--app-canvas').trim();
    const connection = styles.getPropertyValue('--materials-graph-link').trim();
    const anchor = points.get(selected) ?? {x: 0, y: 0, z: 0};
    const extent = Math.max(160, ...[...points.values()].map(point =>
      Math.hypot(point.x - anchor.x, point.y - anchor.y, point.z - anchor.z)));
    const factor = 414 / extent;
    const linked = new Set();
    for (const edge of edges) {
      if (edge.source_id === selected) linked.add(edge.target_id);
      if (edge.target_id === selected) linked.add(edge.source_id);
    }
    projected = entries.map(entry => {
      const point = points.get(entry.id);
      const space = rotate((point.x - anchor.x) * factor, (point.y - anchor.y) * factor, (point.z - anchor.z) * factor);
      const perspective = 880 / (880 - space.z);
      const center = entry.id === selected;
      const radius = clamp((center ? 46 : linked.has(entry.id) ? 14.5 : 9.5) * perspective * scale, center ? 21 : 3, center ? 49 : 24);
      const fontSize = clamp(16 * scale, 13, 16);
      ctx.font = '650 ' + fontSize + 'px ' + font;
      const rx = center ? Math.min(108, Math.max(radius, ctx.measureText(title(entry)).width / 2 + 20)) : radius;
      return {
        entry, color: point.color, center, fontSize, x: width * .46 + camera.x + space.x * perspective * scale,
        y: height * .455 + camera.y + space.y * perspective * scale, z: space.z, radius, rx,
      };
    }).sort((a, b) => a.z - b.z);

    const byId = new Map(projected.map(node => [node.entry.id, node]));
    for (const active of [false, true]) {
      for (const edge of edges) {
        const from = byId.get(edge.source_id), to = byId.get(edge.target_id);
        if ((from.center || to.center) !== active) continue;
        const dx = to.x - from.x, dy = to.y - from.y;
        const length = Math.hypot(dx, dy);
        const ux = dx / length, uy = dy / length;
        const edgeRadius = node => 1 / Math.hypot(ux / node.rx, uy / node.radius);
        const start = edgeRadius(from), end = edgeRadius(to);
        if (length < start + end + 5) continue;
        const endX = to.x - ux * end, endY = to.y - uy * end;
        const color = active ? connection : from.color;
        ctx.globalAlpha = active ? .97 : clamp(.36 + (from.z + to.z) / 2100, .12, .55);
        ctx.strokeStyle = ctx.fillStyle = color;
        ctx.lineWidth = active ? 1.8 : 1;
        ctx.beginPath();
        const startX = from.x + ux * start, startY = from.y + uy * start;
        ctx.moveTo(startX, startY);
        if (active) {
          const curve = 31 * uy;
          ctx.quadraticCurveTo((startX + endX) / 2 + uy * curve, (startY + endY) / 2 - ux * curve, endX, endY);
        } else ctx.lineTo(endX, endY);
        ctx.stroke();
        const tip = active ? 9 : 5;
        ctx.beginPath();
        ctx.moveTo(endX, endY);
        ctx.lineTo(endX - ux * tip + uy * tip * .47, endY - uy * tip - ux * tip * .47);
        ctx.lineTo(endX - ux * tip - uy * tip * .47, endY - uy * tip + ux * tip * .47);
        ctx.fill();
      }
    }

    const foreground = [];
    for (const node of projected) {
      const {x, y, radius, rx, center, color, entry} = node;
      const direct = linked.has(entry.id);
      ctx.globalAlpha = center || direct ? 1 : clamp(.57 + node.z / 730, .32, .9);
      ctx.shadowColor = center ? '#409eff' : color;
      ctx.shadowBlur = center ? 30 : direct ? 10 : 2;
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(rx / radius, 1);
      if (center) {
        const sphere = ctx.createRadialGradient(0, 0, 0, 0, 0, radius * 1.04);
        sphere.addColorStop(0, '#162946');
        sphere.addColorStop(.64, '#1b385f');
        sphere.addColorStop(.93, '#409ced');
        sphere.addColorStop(1, '#b4eaff');
        ctx.fillStyle = sphere;
      } else {
        const light = ctx.createRadialGradient(-radius * .24, -radius * .66, 0, 0, 0, radius * 1.06);
        light.addColorStop(0, direct ? '#d7f5ff' : color);
        light.addColorStop(.38, direct ? '#83c6ff' : color);
        light.addColorStop(1, '#223140');
        ctx.fillStyle = light;
      }
      ctx.beginPath();
      ctx.arc(0, 0, radius, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
      ctx.shadowBlur = 0;
      if (center || direct) foreground.push(node);
    }
    ctx.globalAlpha = 1;
    // Draw labels last, with a backdrop stroke for contrast over crossed links.
    const occupied = [];
    foreground.sort((a, b) => Number(b.center) - Number(a.center) || b.z - a.z);
    const colors = new Set(foreground.map(node => node.color));
    if (width >= 700 && entries.length < 40) {
      for (const node of [...projected].reverse()) {
        if (colors.has(node.color)) continue;
        foreground.push(node);
        colors.add(node.color);
      }
    }
    for (const node of foreground) {
      const label = title(node.entry);
      ctx.font = (node.center ? '650 ' + node.fontSize + 'px ' : '500 13px ') + font;
      const maxWidth = node.center ? node.rx * 2 - 20 : 210;
      const textWidth = Math.min(ctx.measureText(label).width, maxWidth);
      const x = clamp(node.center ? node.x - textWidth / 2 : node.x + node.radius + 10, 7, Math.max(7, width - textWidth - 7));
      const y = node.center ? node.y + node.fontSize * .33 : node.y + 5;
      if (y < 24 || y > height - 52 || occupied.some(box => x < box.right && x + textWidth > box.x && Math.abs(y - box.y) < 24)) continue;
      occupied.push({x, y, right: x + textWidth});
      ctx.lineWidth = 4;
      ctx.strokeStyle = node.center ? '#162946' : backdrop;
      ctx.lineJoin = 'round';
      ctx.strokeText(label, x, y, maxWidth);
      ctx.fillStyle = node.center ? '#f1f6ff' : text;
      ctx.fillText(label, x, y, maxWidth);
    }
    if (entries.length && width >= 420) drawAxes(width - 42, height - 80, font, text);
  }

  function drawAxes(x, y, font, text) {
    const axes = [
      [rotate(.8, .24, .46), 'X', '#d97b83'],
      [rotate(.57, .35, -.63), 'Y', '#7ab98c'],
      [rotate(0, -.88, .17), 'Z', '#72b9ee'],
    ];
    ctx.font = '12px ' + font;
    ctx.lineWidth = 1.4;
    for (const [axis, label, color] of axes) {
      ctx.strokeStyle = color;
      ctx.fillStyle = text;
      const dx = axis.x * 24, dy = axis.y * 24;
      ctx.beginPath();
      ctx.moveTo(x, y); ctx.lineTo(x + dx, y + dy); ctx.stroke();
      ctx.fillText(label, x + dx * 1.42 - 4, y + dy * 1.42 + 4);
    }
  }

  function zoom(amount) {
    camera.zoom = clamp(camera.zoom * amount, .28, 5);
    requestDraw();
  }

  function reset() {
    Object.assign(camera, initial);
    requestDraw();
  }

  function fit() {
    Object.assign(camera, {zoom: initial.zoom, x: initial.x, y: initial.y});
    requestDraw();
  }

  function pick(x, y) {
    return [...projected].reverse().find(point =>
      Math.hypot((point.x - x) / (point.rx + 7), (point.y - y) / (point.radius + 7)) <= 1);
  }

  function listen(event, handler, options) {
    canvas.addEventListener(event, handler, {...options, signal: events.signal});
  }

  listen('pointerdown', event => {
    if (!event.isPrimary || (event.button !== 0 && event.button !== 2)) return;
    dragging = {id: event.pointerId, x: event.clientX, y: event.clientY, moved: false, pan: event.shiftKey || event.button === 2};
    canvas.setPointerCapture(event.pointerId);
  });
  listen('pointermove', event => {
    if (dragging?.id !== event.pointerId) {
      canvas.classList.toggle('hits-node', Boolean(pick(event.offsetX, event.offsetY)));
      return;
    }
    const dx = event.clientX - dragging.x, dy = event.clientY - dragging.y;
    if (!dragging.moved && Math.hypot(dx, dy) < 4) return;
    dragging.moved = true;
    dragging.x = event.clientX; dragging.y = event.clientY;
    if (dragging.pan) {
      camera.x += dx; camera.y += dy;
    } else {
      camera.yaw += dx * .009;
      camera.pitch += dy * .009;
    }
    requestDraw();
  });
  listen('pointerup', event => {
    if (dragging?.id !== event.pointerId) return;
    if (!dragging.moved && !dragging.pan) {
      const rect = canvas.getBoundingClientRect();
      const node = pick(event.clientX - rect.left, event.clientY - rect.top);
      if (node) onSelect(node.entry.id);
    }
    dragging = null;
  });
  listen('lostpointercapture', () => { dragging = null; });
  listen('contextmenu', event => event.preventDefault());
  listen('wheel', event => {
    event.preventDefault();
    zoom(Math.exp(-clamp(event.deltaY, -100, 100) * .003));
  }, {passive: false});
  listen('keydown', event => {
    if (event.key === '+') zoom(1.2);
    else if (event.key === '-') zoom(1 / 1.2);
    else if (event.key === '0') reset();
    else if (event.key === 'ArrowLeft') camera.yaw -= .16;
    else if (event.key === 'ArrowRight') camera.yaw += .16;
    else if (event.key === 'ArrowUp') camera.pitch -= .16;
    else if (event.key === 'ArrowDown') camera.pitch += .16;
    else return;
    event.preventDefault();
    requestDraw();
  });

  const observer = new ResizeObserver(requestDraw);
  observer.observe(canvas);
  const theme = new MutationObserver(requestDraw);
  theme.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
  return {
    set(nodes, relations, focus) {
      if (nodes !== entries || relations !== edges || focus !== selected) {
        points = layout(nodes, relations, focus);
        entries = nodes; edges = relations;
      }
      selected = focus;
      requestDraw();
    },
    zoom, reset, fit,
    dispose() { events.abort(); observer.disconnect(); theme.disconnect(); cancelAnimationFrame(frame); },
  };
}
