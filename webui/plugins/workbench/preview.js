import {fileSelectionActions} from '../../core/file-selection.js';
import {element} from './dom.js';
import {parseDelimited} from './delimited.js';

const HTML_POLICY = "default-src 'none'; style-src 'unsafe-inline' data:; img-src data:; font-src data:; media-src data:; form-action 'none'; base-uri 'none'";
export const isHTML = filename => /\.(html?|xhtml)$/i.test(filename);
const note = text => element('p', 'workbench-note', text);
const source = text => text ? element('pre', 'workbench-text', text) : note('空文件');

function htmlPreview(text, filename, selectable) {
  const frame = element('iframe', 'workbench-document');
  frame.title = filename;
  // Let the parent read the selection. The frame never receives allow-scripts.
  frame.setAttribute('sandbox', selectable ? 'allow-same-origin' : '');
  frame.referrerPolicy = 'no-referrer';
  frame.srcdoc = '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="' +
    HTML_POLICY + '">' + text;
  return {node: frame, framed: selectable};
}

function markdownPreview(text, renderer) {
  const markdown = element('div', 'workbench-markdown');
  markdown.innerHTML = renderer.render(text);
  for (const copy of markdown.querySelectorAll('.copy')) {
    copy.onclick = () => navigator.clipboard?.writeText(copy.closest('.code').querySelector('code').textContent);
  }
  return markdown;
}

function tablePreview(text, delimiter) {
  const data = parseDelimited(text, delimiter);
  if (!data?.rows.length) return null;
  const wrapper = element('div', 'workbench-table-wrap');
  const table = element('table', 'workbench-table');
  const head = table.createTHead().insertRow();
  const body = table.createTBody();
  for (let index = 0; index < data.columns; index++) {
    const cell = element('th', '', data.rows[0][index]);
    cell.scope = 'col';
    head.append(cell);
  }
  for (const values of data.rows.slice(1)) {
    const row = body.insertRow();
    for (let index = 0; index < data.columns; index++) row.insertCell().textContent = values[index] ?? '';
  }
  wrapper.append(table);
  if (data.truncated) wrapper.append(note('预览最多显示 200 行数据、50 列。'));
  return wrapper;
}

function mediaPreview(mime, url, filename, signal) {
  if (mime === 'application/pdf') {
    if (navigator.pdfViewerEnabled === false) {
      const link = element('a', '', '下载 PDF');
      link.href = url;
      link.download = filename.replace(/\.pptx?$/i, '.pdf');
      const message = note('当前浏览器无法在页面内预览 PDF。');
      message.append(' ', link);
      return message;
    }
    const frame = element('iframe', 'workbench-document');
    frame.title = filename;
    frame.src = url;
    return frame;
  }
  const type = mime.split('/')[0];
  const media = element(type === 'image' ? 'img' : type, 'workbench-media');
  if (type === 'image') {
    media.alt = filename;
    media.tabIndex = 0;
    media.setAttribute('role', 'button');
    media.title = '查看原始尺寸';
    media.onclick = () => {
      const original = media.classList.toggle('original-size');
      media.title = original ? '适应面板' : '查看原始尺寸';
    };
    media.onkeydown = event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        media.click();
      }
    };
  } else {
    media.controls = true;
    media.preload = 'metadata';
    media.setAttribute('aria-label', filename);
    if (type === 'video') media.playsInline = true;
  }
  media.onerror = () => {
    if (!signal.aborted) media.replaceWith(note('浏览器无法显示此文件，文件可能已损坏或编码不受支持。'));
  };
  media.src = url;
  return media;
}

export async function renderFile(response, filename, renderer, signal, selectable = false) {
  const mime = response.headers.get('Content-Type')?.split(';')[0] ?? '';
  if (mime === 'application/json' && isHTML(filename)) {
    const document = await response.json();
    if (signal.aborted) return null;
    return document.source.trim() ? {...htmlPreview(document.html ?? document.source, filename, selectable), text: document.source}
      : {node: note('空文件')};
  }
  if (mime === 'application/pdf' || /^(image|video|audio)\//.test(mime)) {
    const blob = await response.blob();
    if (signal.aborted) return null;
    const url = URL.createObjectURL(blob);
    signal.addEventListener('abort', () => URL.revokeObjectURL(url), {once: true});
    const svg = mime === 'image/svg+xml' ? await blob.text() : undefined;
    if (signal.aborted) return null;
    const node = mediaPreview(mime, url, filename, signal);
    return {node, pdf: mime === 'application/pdf' && node.tagName === 'IFRAME',
      media: true, text: svg};
  }

  const text = await response.text();
  if (signal.aborted) return null;
  if (!text.trim()) return {node: note('空文件')};
  if (isHTML(filename)) return {...htmlPreview(text, filename, selectable), text};
  if (/\.(md|markdown|mkd)$/i.test(filename)) return {node: markdownPreview(text, renderer), text};
  if (/\.(csv|tsv)$/i.test(filename)) {
    const table = tablePreview(text, /\.tsv$/i.test(filename) ? '\t' : ',');
    if (table) return {node: table, text};
  }
  return {node: source(text), sourceLines: true};
}

export {source};

// A tab owns its view and selection listeners for the lifetime of its request.
export function mountPreview(content, {preview, viewer, display, path, addReference, signal}) {
  let selectionView, showingSource = false;
  const offsets = new Map();
  signal.addEventListener('abort', () => {
    selectionView?.abort();
    display.onclick = null;
  }, {once: true});

  function show() {
    selectionView?.abort();
    const view = showingSource ? {node: source(content.text), sourceLines: true} : content;
    preview.replaceChildren(view.node);
    if (path && addReference && (!view.media || view.pdf)) {
      selectionView = new AbortController();
      fileSelectionActions(viewer, path, addReference, {...view, signal: selectionView.signal});
    }
    preview.scrollTop = offsets.get(showingSource) || 0;
    display.textContent = showingSource ? '预览' : '源码';
    display.title = showingSource ? '查看渲染效果' : '查看源码';
  }

  show();
  display.hidden = content.text === undefined;
  if (!display.hidden) display.onclick = () => {
    offsets.set(showingSource, preview.scrollTop);
    showingSource = !showingSource;
    show();
  };
}
