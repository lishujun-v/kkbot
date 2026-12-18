import assert from 'node:assert/strict';
import {PluginRuntime} from '../../kkbot/webui/core/runtime.js';
import * as flow from '../../kkbot/webui/plugins/flow/main.js';

const nodes = new Map();
function element(id) {
  if (!nodes.has(id)) nodes.set(id, {hidden: false, textContent: '', classList: {remove(){}, toggle(){return false;}}, setAttribute(){}, querySelectorAll(){return [];}});
  return nodes.get(id);
}
const added = [];
globalThis.document = {
  createElement: () => ({setAttribute(){}, remove(){}}),
  querySelector: selector => selector === '[data-slot="composer.actions"]' ? {append(node){added.push(node);}} : null,
  querySelectorAll: () => [],
};
const order = [];
const runtime = new PluginRuntime({dom: {byId: element}});
const consumer = {name:'consumer', inject:['flow'], apply(ctx){ order.push('consumer'); assert.ok(ctx.get('flow')); }};
await runtime.start([consumer, flow]);
assert.deepEqual(order, ['consumer']);
const service = runtime.services.get('flow');
element('flow').hidden = true;
service.start();
service.event({type:'node', node:'llm', status:'running'});
service.event({type:'model_retry'});
assert.match(element('flow-detail').textContent, /正在重试/);
service.event({type:'model_delta', kind:'thinking', content:'继续处理'});
assert.equal(element('flow-detail').textContent, '正在处理任务…');
assert.equal(element('flow').hidden, true, 'progress must not open the panel');
assert.equal(added.length, 0, 'execution graph has no composer button');
service.open();
assert.equal(element('flow').hidden, false, 'user can open the panel during a run');
service.hide();
assert.equal(element('flow').hidden, true);
await runtime.dispose();
assert.equal(runtime.services.has('flow'), false);
await assert.rejects(new PluginRuntime().start([{name:'missing', inject:['unknown'], apply(){}}]), /Missing or cyclic/);
