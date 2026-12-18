import assert from 'node:assert/strict';
import {parseDelimited} from '../../kkbot/webui/plugins/workbench/delimited.js';
import {renderFile} from '../../kkbot/webui/plugins/workbench/preview.js';
import {changesPane} from '../../kkbot/webui/plugins/artifacts/changes.js';

const {rows, columns, truncated} = parseDelimited('\uFEFF名称,备注\r\n甲,"带,逗号"\r\n乙,"跨\r\n行和""引号""",\r\n', ',');
assert.deepEqual(rows, [['名称', '备注'], ['甲', '带,逗号'], ['乙', '跨\r\n行和"引号"', '']]);
assert.equal(columns, 3);
assert.equal(truncated, false);
assert.deepEqual(parseDelimited('a\tb\n\tc', '\t').rows, [['a', 'b'], ['', 'c']]);
assert.equal(parseDelimited('a,"unfinished', ','), null);
assert.equal(parseDelimited('name\n' + 'item\n'.repeat(200), ',').truncated, false);
assert.equal(parseDelimited('name\n' + 'item\n'.repeat(201), ',').rows.length, 201);
assert.equal(parseDelimited('name\n' + 'item\n'.repeat(201), ',').truncated, true);
assert.equal(parseDelimited('value,'.repeat(50), ',').columns, 50);
assert.equal(parseDelimited('value,'.repeat(50), ',').truncated, true);

class Node {
  constructor(tag) { this.tag = tag; this.tagName = tag.toUpperCase(); this.attributes = {}; this.children = []; }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  get childElementCount() { return this.children.length; }
  createTHead() { return this.add('thead'); }
  createTBody() { return this.add('tbody'); }
  insertRow() { return this.add('tr'); }
  insertCell() { return this.add('td'); }
  querySelectorAll() { return []; }
  add(tag) { const node = new Node(tag); this.append(node); return node; }
}
globalThis.document = {createElement: tag => new Node(tag)};
const controller = new AbortController();
const response = (text, type = 'text/plain; charset=utf-8') =>
  new Response(text, {headers: {'Content-Type': type}});
const render = (text, file, type) => renderFile(response(text, type), file,
  {render: content => '<h1>' + content.slice(2) + '</h1>'}, controller.signal);
const html = await render(JSON.stringify({source: '<h1>Original</h1>', html: '<h1>Bundled</h1>'}),
  'index.html', 'application/json');
assert.equal(html.node.tag, 'iframe');
assert.equal(html.node.attributes.sandbox, '');
assert.match(html.node.srcdoc, /Content-Security-Policy.*default-src 'none'.*<h1>Bundled<\/h1>/);
assert.equal(html.text, '<h1>Original</h1>');
const selectable = await renderFile(response('<p>Selection</p>'), 'index.html', {}, controller.signal, true);
assert.equal(selectable.node.attributes.sandbox, 'allow-same-origin');
assert.match(selectable.node.srcdoc, /default-src 'none'/);
assert.equal((await render('# Title', 'readme.md')).node.innerHTML, '<h1>Title</h1>');
const table = (await render('name,value\ntext,<img>', 'data.csv')).node.children[0];
assert.equal(table.children[0].children[0].children[1].scope, 'col');
assert.equal(table.children[1].children[0].children[1].textContent, '<img>');
assert.equal((await render('a,"unfinished', 'malformed.csv')).node.tag, 'pre');
assert.equal((await render('{"x":1}', 'settings.json')).node.tag, 'pre');
const video = (await render('video', 'demo.mp4', 'video/mp4')).node;
assert.equal(video.tag, 'video');
assert.equal(video.controls, true);
assert.equal(await (await fetch(video.src)).text(), 'video');
const browser = {pdfViewerEnabled: true};
Object.defineProperty(globalThis, 'navigator', {value: browser});
const deck = await render('%PDF-1.7', 'Planning.PPTX', 'application/pdf');
assert.equal(deck.node.tag, 'iframe');
assert.equal(deck.node.title, 'Planning.PPTX');
assert.equal(deck.pdf, true);
browser.pdfViewerEnabled = false;
const fallback = await render('%PDF-1.7', 'Planning.PPTX', 'application/pdf');
assert.equal(fallback.node.children[1].download, 'Planning.pdf');
assert.equal(fallback.pdf, false);
controller.abort();
await assert.rejects(fetch(video.src));
await assert.rejects(fetch(deck.node.src));
assert.equal(await render('cancelled', 'x.txt'), null);


const {pane, update} = changesPane();
const [bar, files] = pane.children;
const [heading, rounds] = bar.children;
const patch = (path, change, diff) => ({path, change, diff, diff_status: 'ready'});
const run = (id, file) => ({id, events: [{type: 'workspace_files', diffs: true, files: [file]}]});
const chat = {id: 'chat', runs: [
  run('old', patch('old.html', 'deleted', ['-<p>old</p>'])),
  run('new', patch('new.html', 'added', ['+<img onerror="bad">'])),
]};
update(chat, 'new');
assert.equal(heading.textContent, '1 个文件改动');
assert.equal(rounds.value, 'new');
assert.equal(files.children[0].open, true);
assert.equal(files.children[0].children[1].children[0].children[0].textContent, '+<img onerror="bad">\n');
rounds.value = 'old';
rounds.onchange();
assert.equal(files.children[0].children[0].children[0].textContent, 'old.html');
update({id: 'another-chat', runs: []});
assert.equal(rounds.hidden, true);
assert.match(files.children[0].textContent, /暂无文件改动/);
