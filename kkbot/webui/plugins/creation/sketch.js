import {button, element} from './ui.js';

export function createSketch(project, colors, changed) {
  const section = element('section', 'creation-sketch');
  const title = element('h2', '', '草图');
  const tools = element('div', 'creation-sketch-tools');
  const palette = element('div', 'creation-palette');
  palette.setAttribute('role', 'group');
  palette.setAttribute('aria-label', '画笔颜色');
  const undo = button('撤销');
  const redo = button('重做');
  const notice = element('p', 'creation-sketch-notice');
  notice.setAttribute('role', 'status');
  const canvas = element('canvas', 'creation-canvas');
  canvas.width = 1000;
  canvas.height = 625;
  canvas.setAttribute('aria-label', '自由绘图画布');
  canvas.textContent = '当前浏览器无法显示画布。';
  section.append(title, tools, canvas, notice);
  const ink = canvas.getContext('2d');
  const removed = [];
  let active;
  let pointer;
  let color = colors[0];
  let pointCount = project.strokes.reduce((sum, stroke) => sum + stroke.points.length, 0);
  let version = 0;
  let uploaded;
  const names = ['炭黑', '靛蓝', '玫红', '深绿'];
  for (const [index, value] of colors.entries()) {
    const swatch = button(names[index], 'creation-swatch');
    swatch.style.setProperty('--swatch', value);
    swatch.setAttribute('aria-pressed', String(color === value));
    swatch.onclick = () => {
      color = value;
      for (const control of palette.children) control.setAttribute('aria-pressed', String(control === swatch));
    };
    palette.append(swatch);
  }
  const widthLabel = element('label', '', '粗细');
  const width = element('select');
  for (const [label, size] of [['细', 2], ['中', 4], ['粗', 8]]) width.append(new Option(label, size));
  width.value = '4';
  widthLabel.append(width);
  tools.append(palette, widthLabel, undo, redo);

  function segment(stroke, from, to) {
    ink.strokeStyle = ink.fillStyle = stroke.color;
    if (from === to) {
      ink.beginPath();
      ink.arc(...to, stroke.width / 2, 0, Math.PI * 2);
      ink.fill();
      return;
    }
    ink.lineWidth = stroke.width;
    ink.lineCap = ink.lineJoin = 'round';
    ink.beginPath();
    ink.moveTo(...from);
    ink.lineTo(...to);
    ink.stroke();
  }

  function redraw() {
    ink.fillStyle = '#fff';
    ink.fillRect(0, 0, canvas.width, canvas.height);
    for (const stroke of project.strokes) {
      stroke.points.forEach((point, index) => segment(stroke, stroke.points[index - 1] || point, point));
    }
    undo.disabled = !project.strokes.length || Boolean(active);
    redo.disabled = !removed.length || Boolean(active);
  }

  function markChanged() {
    version += 1;
    notice.textContent = '';
    changed();
  }

  function coordinate(event) {
    const rect = canvas.getBoundingClientRect();
    return [Math.round(Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * canvas.width),
      Math.round(Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)) * canvas.height)];
  }

  canvas.onpointerdown = event => {
    if (pointer !== undefined || event.button !== 0) return;
    if (pointCount >= 20000 || project.strokes.length >= 1000) {
      notice.textContent = '画板已达笔迹上限，可撤销部分笔划。';
      return;
    }
    canvas.setPointerCapture(event.pointerId);
    pointer = event.pointerId;
    const point = coordinate(event);
    active = {color, width: Number(width.value), points: [point]};
    project.strokes.push(active);
    removed.length = 0;
    pointCount += 1;
    undo.disabled = redo.disabled = true;
    segment(active, point, point);
    markChanged();
  };
  canvas.onpointermove = event => {
    if (!active || event.pointerId !== pointer || pointCount >= 20000) return;
    const point = coordinate(event);
    const last = active.points.at(-1);
    if (point[0] === last[0] && point[1] === last[1]) return;
    active.points.push(point);
    pointCount += 1;
    segment(active, last, point);
    markChanged();
  };
  function endStroke(event) {
    if (event.pointerId !== pointer) return;
    active = undefined;
    pointer = undefined;
    undo.disabled = !project.strokes.length;
  }
  canvas.onpointerup = canvas.onpointercancel = canvas.onlostpointercapture = endStroke;
  undo.onclick = () => {
    const stroke = project.strokes.pop();
    pointCount -= stroke.points.length;
    removed.push(stroke);
    redraw();
    markChanged();
  };
  redo.onclick = () => {
    const stroke = removed.pop();
    pointCount += stroke.points.length;
    project.strokes.push(stroke);
    redraw();
    markChanged();
  };

  async function attachment() {
    if (!project.strokes.length) return null;
    if (uploaded?.version === version) return uploaded.path;
    const captured = version;
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (!blob) throw new Error('无法生成草图附件，请重试。');
    const form = new FormData();
    form.append('file', blob, 'creation-sketch.png');
    const response = await fetch('/api/attachments', {method: 'POST', body: form});
    if (!response.ok) throw new Error('无法上传草图，请重试。');
    const {path} = await response.json();
    uploaded = {version: captured, path};
    return path;
  }

  redraw();
  return {section, attachment};
}
