export function element(tag, className = '', text = '') {
  const node = document.createElement(tag);
  node.className = className;
  if (text) node.textContent = text;
  return node;
}

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  svg.classList.add('ui-icon');
  svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', '/assets/icons.svg#' + name);
  svg.append(use);
  return svg;
}

export function button(label, className = 'rail-page-action', glyph) {
  const node = element('button', className);
  node.type = 'button';
  if (glyph) node.append(icon(glyph));
  node.append(label);
  return node;
}

export async function request(path = '', options) {
  const response = await fetch('/api/creation' + path, options);
  if (!response.ok) {
    const failure = await response.json().catch(() => ({}));
    throw new Error(failure.error || '无法保存或读取项目，请重试。');
  }
  return response.json();
}

export function json(method, payload) {
  return {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)};
}
