import assert from 'node:assert/strict';
import {projectRun} from '../../kkbot/webui/plugins/trajectory/main.js';
const rows=projectRun({prompt:'question',events:[
  {type:'trace_context',system:'instructions',context:'Memory:\nremember this'},
  {type:'model_delta',iteration:1,kind:'thinking',content:'secret'},
  {type:'model_delta',iteration:1,kind:'content',content:'check'},
  {type:'trace_assistant',iteration:1,content:'check'},
  {type:'tool_start',tool:'bash',arguments:'{"command":"pwd"}'},
  {type:'tool_result',tool:'bash',content:{stdout:'/tmp'}},
  {type:'model_delta',iteration:2,kind:'content',content:'answer'},
  {type:'response',content:'answer'},
]});
assert.deepEqual(rows.map(row=>row.kind),['system','user','context','assistant','tool_call','tool_result','assistant']);
assert.doesNotMatch(JSON.stringify(rows),/secret/);
assert.equal(rows[2].content,'Memory:\nremember this');
assert.equal(rows[2].notice,false);
assert.equal(rows.at(-1).content,'answer');
const old=projectRun({prompt:'old',events:[{type:'response',content:'done'}]});
assert.match(old[0].content,/未记录/);
assert.equal(old.at(-1).content,'done');
const legacy=projectRun({prompt:'old',events:[{type:'trace_context',system:'combined',history:[],tools:[]}]});
assert.match(legacy[0].content,/完整 system/);
assert.match(legacy[2].content,/未单独记录/);
assert.equal(legacy[2].notice,true);
const empty=projectRun({events:[{type:'trace_context',system:'instructions',context:'  '}]});
assert.equal(empty[2].notice,true);
assert.match(empty[2].content,/没有拼入/);
const code=projectRun({events:[
  {type:'code_workflow_selected',name:'bug-fix',title:'修 Bug',summary:'先复现'},
  {type:'tool_result',tool:'bash',call_id:'b',content:{stdout:'checked',exit_code:3}},
  {type:'code_command_evidence',call_id:'b',command:'run check',step_id:'verify',exit_code:3},
]});
assert.equal(code[3].detail,'修 Bug');
assert.equal(code[3].content,'先复现');
assert.match(code[4].detail,/退出码 3/);
assert.match(code[4].content,/计划步骤 verify/);
