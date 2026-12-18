import assert from 'node:assert/strict';
import {apply} from '../../kkbot/webui/plugins/message-renderer/main.js';
let renderer;
apply({get(){return {escapeHTML:s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))};},provide(_,value){renderer=value;}});
const html=renderer.render('## Title\n\n| A | B |\n| --- | --- |\n| x | y |\n\n```sh\necho <ok>\n```\n\n[bad](javascript:alert(1))');
assert.match(html, /<h2>Title<\/h2>/);
assert.match(html, /<table>/);
assert.match(html, /echo &lt;ok&gt;/);
assert.doesNotMatch(html, /href="javascript:/);
assert.match(renderer.render('<img src=x onerror=alert(1)>'), /&lt;img/);
const delivery = renderer.render('**[查看教程](<文档/库乐队 教程.md>)**\n\n`文档/库乐队 教程.md`\n\n[网页](https://example.com)\n\n[猜测](missing.md)\n\n```md\n[示例](<文档/库乐队 教程.md>)\n```',
  path => path === '文档/库乐队 教程.md' ? {path,href:'/api/file?path='+encodeURIComponent(path)+'&preview=1'} : undefined);
assert.equal(delivery.match(/data-artifact-path=/g).length, 2);
assert.match(delivery, /<strong><a class="artifact-link" href="\/api\/file\?path=.*&amp;preview=1".*>库乐队 教程.md<\/a><\/strong>/);
assert.match(delivery, /href="https:\/\/example.com"/);
assert.match(delivery, /\[猜测\]\(missing.md\)/);
