export function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

export function icon(name) {
  return '<svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#'+name+'"></use></svg>';
}

export function iconButton(label, glyph) {
  const button = element('button', 'artifact-icon-button');
  button.type = 'button';
  button.title = label;
  button.setAttribute('aria-label', label);
  button.innerHTML = icon(glyph);
  return button;
}

export function endpoint(operation, workdir, params = {}) {
  return '/api/workbench/'+operation+'?'+new URLSearchParams({workdir, ...params});
}
