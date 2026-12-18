import assert from 'node:assert/strict';
import {planSnapshot} from '../../kkbot/webui/plugins/plan-view/main.js';

assert.equal(planSnapshot({events:[]}), null);
const run = {status:'running', events:[
  {type:'plan_created', steps:[{id:'a',title:'查找'}, {id:'b',title:'整理'}]},
  {type:'plan_step',step_id:'a',status:'running'},
  {type:'tool_start',call_id:'1',tool:'web_search'},
  {type:'tool_result',call_id:'1',content:{error:'timeout'}},
  {type:'plan_step',step_id:'a',status:'completed',message:'已找到资料'},
  {type:'plan_step',step_id:'b',status:'running'},
  {type:'tool_start',call_id:'2',tool:'bash'},
]};
let snapshot = planSnapshot(run);
assert.deepEqual(snapshot.steps, [
  {id:'a',title:'查找',status:'completed'},
  {id:'b',title:'整理',status:'running'},
]);
run.status='cancelled';
snapshot=planSnapshot(run);
assert.equal(snapshot.steps[1].status, 'cancelled');
run.status='running';
run.events.push({type:'plan_created', steps:[{id:'a',title:'恢复'}]}, {type:'plan_step',step_id:'a',status:'running'});
snapshot=planSnapshot(run);
assert.equal(snapshot.steps.length, 1);
assert.equal(snapshot.steps[0].title, '恢复');
assert.equal(snapshot.steps[0].status, 'running');
console.log('plan-view: ok');
