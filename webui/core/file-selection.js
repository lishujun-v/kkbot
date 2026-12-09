export const MAX_FILE_SELECTION = 4000;

const wellFormed = text => text.replace(/[\uD800-\uDFFF]/gu, '\uFFFD');
const tooLong = text => text.length > MAX_FILE_SELECTION * 2 ||
  (text.length > MAX_FILE_SELECTION && Array.from(text).length > MAX_FILE_SELECTION);

function readFileSelection(root, sourceLines) {
  const selection = root?.ownerDocument.getSelection();
  if (!selection?.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return null;
  const text = selection.toString();
  if (!text.trim()) return null;
  if (tooLong(text)) return {tooLong: true};
  const beforeRange = range.cloneRange();
  const afterRange = range.cloneRange();
  beforeRange.selectNodeContents(root);
  beforeRange.setEnd(range.startContainer, range.startOffset);
  afterRange.selectNodeContents(root);
  afterRange.setStart(range.endContainer, range.endOffset);
  const preceding = beforeRange.toString();
  const lineStart = sourceLines ? preceding.split(/\r\n|\n|\r/).length : null;
  const lineEnd = sourceLines ? lineStart + text.replace(/(?:\r\n|\n|\r)$/, '').split(/\r\n|\n|\r/).length - 1 : null;
  return {text: wellFormed(text), before: wellFormed(preceding.slice(-800)),
    after: wellFormed(afterRange.toString().slice(0, 800)), line_start: lineStart, line_end: lineEnd};
}

export function fileSelectionActions(host, path, addReference, {node, sourceLines, framed, pdf, signal}) {
  const actions = document.createElement('div');
  actions.className = 'file-selection-actions';
  actions.hidden = !pdf;
  const tip = document.createElement('span');
  tip.setAttribute('role', 'status');
  const add = document.createElement('button');
  add.type = 'button';
  add.textContent = '添加到对话';
  add.onmousedown = event => event.preventDefault();
  actions.append(tip, add);
  host.append(actions);
  signal.addEventListener('abort', () => actions.remove(), {once: true});
  let selected = null;

  function update(value) {
    selected = value;
    actions.hidden = !value;
    add.disabled = Boolean(value?.tooLong);
    tip.textContent = value?.tooLong ? '选区超过 4000 字，请缩小范围' : '已选中文字';
  }

  add.onclick = () => {
    if (selected && !selected.tooLong && addReference({path, ...selected})) update(null);
  };
  if (pdf) {
    const input = document.createElement('textarea');
    input.rows = 2;
    input.placeholder = '粘贴从 PDF 复制的文字';
    input.setAttribute('aria-label', input.placeholder);
    tip.replaceWith(input);
    add.disabled = true;
    input.oninput = () => {
      const text = input.value;
      const exceedsLimit = tooLong(text);
      selected = text.trim() && !exceedsLimit
        ? {text: wellFormed(text), before: '', after: '', line_start: null, line_end: null} : null;
      add.disabled = !selected;
      input.setCustomValidity(exceedsLimit ? '请粘贴 4000 字以内的选区' : '');
      if (exceedsLimit) input.reportValidity();
    };
    add.onclick = () => {
      if (selected && addReference({path, ...selected})) {
        input.value = '';
        input.oninput();
      }
    };
  } else if (framed) {
    let frameListeners;
    signal.addEventListener('abort', () => frameListeners?.abort(), {once: true});
    node.addEventListener('load', () => {
      frameListeners?.abort();
      update(null);
      const frameDocument = node.contentDocument;
      // A link may navigate away from the local preview.
      if (frameDocument?.URL !== 'about:srcdoc') return;
      frameListeners = new AbortController();
      frameDocument.addEventListener('selectionchange',
        () => update(readFileSelection(frameDocument.body, false)), {signal: frameListeners.signal});
    }, {signal});
  } else {
    document.addEventListener('selectionchange', () => {
      update(readFileSelection(node, sourceLines));
    }, {signal});
  }
}
