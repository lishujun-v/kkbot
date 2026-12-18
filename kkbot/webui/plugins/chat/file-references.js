export const MAX_FILE_REFERENCES = 5;

export function referenceList(references, remove) {
  const list = document.createElement('div');
  list.className = 'file-references';
  list.setAttribute('aria-label', '文件引用');
  for (const reference of references) {
    const row = document.createElement('div');
    row.className = 'file-reference';
    const details = document.createElement('details');
    const label = document.createElement('summary');
    const filename = reference.path.split('/').at(-1);
    const lines = reference.line_start == null ? '' : ' · '+(reference.line_start === reference.line_end
      ? '第 '+reference.line_start+' 行' : '第 '+reference.line_start+'–'+reference.line_end+' 行');
    label.textContent = filename+lines;
    label.title = reference.path;
    const snippet = document.createElement('blockquote');
    snippet.textContent = reference.text;
    details.append(label, snippet);
    row.append(details);
    if (remove) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = '×';
      button.setAttribute('aria-label', '移除引用 '+filename+lines);
      button.onclick = () => remove(reference);
      row.append(button);
    }
    list.append(row);
  }
  return list;
}
