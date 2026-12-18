import assert from 'node:assert/strict';
import {normalizePreferences} from '../../kkbot/webui/plugins/settings/general/main.js';

assert.equal(normalizePreferences({}).surface_transparency, 50);
assert.equal(normalizePreferences({sidebar_transparency: 72}).surface_transparency, 72);
assert.equal(normalizePreferences({surface_transparency: 30, sidebar_transparency: 72}).surface_transparency, 30);
assert.equal(normalizePreferences({surface_transparency: null}).surface_transparency, 50);
assert.equal(normalizePreferences({surface_transparency: 0}).surface_transparency, 0);

const nodes = new Map();
function element(id) {
  if (!nodes.has(id)) nodes.set(id, {dataset:{}, style:{setProperty(){}}, classList:{toggle(){}}, setAttribute(){}, getAttribute(){return this.src || null;}, removeAttribute(){this.src = '';}, click(){}});
  return nodes.get(id);
}
const app = element('app');
globalThis.document = {createElement:() => ({}), documentElement:{dataset:{}, style:{setProperty(){}}}, querySelector:() => app};
globalThis.matchMedia = () => ({matches:false, addEventListener(){}, removeEventListener(){}});
let saved = {background_enabled:true};
globalThis.fetch = async (url, options) => {
  if (options?.method === 'POST') saved = {...saved, ...JSON.parse(options.body)};
  return {ok:true, json:async () => saved};
};
globalThis.FileReader = class {readAsDataURL() {this.result = 'data:image/png;base64,YWJj'; this.onload();}};
const {apply} = await import('../../kkbot/webui/plugins/settings/general/main.js');
apply({get(name) {return name === 'dom' ? {byId:element} : {register:() => () => {}};}, onDispose(){}, provide(){}});
await new Promise(resolve => setTimeout(resolve, 0));
element('background-file').onchange({target:{files:[{type:'image/png', size:3}], value:'selected'}});
await new Promise(resolve => setTimeout(resolve, 0));
assert.equal(saved.background_image, 'data:image/png;base64,YWJj');
assert.equal(element('background-preview-image').src, saved.background_image);
assert.equal(element('workspace-background').src, saved.background_image);
assert.equal(element('workspace-background').hidden, false);
assert.equal(element('background-message').textContent, '设置已保存');
globalThis.FileReader = class {readAsDataURL() {this.result = 'data:image/png;base64,' + 'A'.repeat(8_500_000); this.onload();}};
element('background-file').onchange({target:{files:[{type:'image/png', size:6 * 1024 * 1024}], value:'selected'}});
await new Promise(resolve => setTimeout(resolve, 0));
assert.equal(element('background-message').textContent, '设置已保存');
assert.equal(element('workspace-background').src, saved.background_image);
element('background-file').onchange({target:{files:[{type:'image/heic', size:3}], value:'selected'}});
assert.match(element('background-message').textContent, /格式不支持/);
element('background-file').onchange({target:{files:[{type:'image/png', size:21 * 1024 * 1024}], value:'selected'}});
assert.match(element('background-message').textContent, /20 MB/);
assert.equal(element('background-message').dataset.state, 'error');
