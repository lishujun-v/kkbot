import assert from 'node:assert/strict';
import {apply} from '../../kkbot/webui/plugins/chat/main.js';

class Element {
  constructor() { this.selectors=new Map(); this.children=[]; this.hidden=false; this.value=''; this.className=''; this.textContent=''; this.style={setProperty(name,value){this[name]=value;}}; this.scrollHeight=42; this.options=[];this.selectedOptions=[];this.dataset={}; this.attributes=new Map(); }
  after(node) { inserted.push(node); }
  before(...nodes) {
    inserted.push(...nodes);
    if(!this.parentNode)return;
    const parent=this.parentNode;
    for(const node of nodes){
      node.remove();
      parent.children.splice(parent.children.indexOf(this),0,node);
      node.parentNode=parent;
    }
  }
  append(...nodes) {
    for(const node of nodes){
      if(typeof node==='object'){node.remove();node.parentNode=this;}
      this.children.push(node);
    }
  }
  replaceChildren(...nodes) {
    for(const node of this.children)if(typeof node==='object')node.parentNode=null;
    this.children=[];
    this.append(...nodes);
  }
  setAttribute(name,value) { this.attributes.set(name,String(value)); }
  removeAttribute(name) { this.attributes.delete(name); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  cloneNode() { return new Element(); }
  addEventListener(type, callback) {
    (this.listeners ??= new Map());
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(callback);
  }
  dispatchEvent(event) {
    for(const callback of this.listeners?.get(event.type) || [])callback(event);
  }
  focus() {}
  closest() { return null; }
  remove() {
    if(!this.parentNode)return;
    const parent=this.parentNode;
    parent.children.splice(parent.children.indexOf(this),1);
    this.parentNode=null;
    this.removals=(this.removals ?? 0)+1;
  }
  querySelector(selector) { if(!this.selectors.has(selector))this.selectors.set(selector,new Element());return this.selectors.get(selector); }
  querySelectorAll() { return []; }
}
const inserted=[], elements=new Map();
const get=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
new Element().append(get('composer'));
for(const id of ['task-mode','execution-mode'])get(id).parentElement=new Element();
globalThis.document={body:new Element(),createElement:()=>new Element(), addEventListener(){}, removeEventListener(){}};
globalThis.location={protocol:'http:', host:'localhost:8765'};
globalThis.Option=class {};
globalThis.fetch=async()=>({ok:true,json:async()=>({workspace:'/workspace',directories:[]})});
globalThis.WebSocket=class { static OPEN=1; constructor(){this.readyState=0;globalThis.testSocket=this;} send(data){this.sent=JSON.parse(data);} };
globalThis.requestAnimationFrame=callback=>callback();
const revealedDiffs=[];
const services={dom:{byId:get,escapeHTML:s=>String(s)},flow:{hide(){},start(){},event(){}},models:{load:async()=>{}},preferences:{getSendKey:()=> 'enter'},sessions:{list:async()=>[]},projects:{list:async()=>[]},'message.renderer':{render:()=>''},trajectory:{open(){}},'task.artifacts':{attach:()=>({update(session,force,id){if(id)revealedDiffs.push([session.id,id]);},renderDelivery(){}})},workbench:{attach:()=>({setWorkdir(){},close(){}})}};
services['kkapps.preview']={attach:()=>({dispose(){},cancelRun(){}})};
services['plan.view']={attach:()=>({update(){}})};
let selectedEffort='high';
services.models.reasoningEffort=()=>selectedEffort;
apply({get:name=>services[name],provide:(name, service)=>{services[name]=service;},onDispose(){}});
const queue=inserted.find(node=>node.className==='pending-list');
assert.ok(queue, 'queue is mounted');
assert.equal(queue.hidden,true,'an empty queue must be hidden on initial load');
assert.equal(get('task-mode').value,'code');
assert.equal(get('execution-mode').value,'auto');
get('prompt').value='first';get('composer').onsubmit({preventDefault(){}});
selectedEffort='low';
get('task-mode').value='research';
get('prompt').value='second';get('composer').onsubmit({preventDefault(){}});
assert.equal(queue.hidden,false,'a queued message must be visible');
assert.equal(queue.children.length,1);
queue.children[0].children[1].onclick();
assert.equal(queue.hidden,true,'removing the last queued message hides the queue');

// Exercise the real WebSocket callback and DOM rendering while model output stalls.
const originalSetTimeout=globalThis.setTimeout, originalClearTimeout=globalThis.clearTimeout;
const originalSetInterval=globalThis.setInterval, originalClearInterval=globalThis.clearInterval;
const originalPerformance=globalThis.performance;
let timer=null, tick=null, clock=0;
globalThis.setTimeout=callback=>{timer=callback;return 1;};
globalThis.clearTimeout=()=>{timer=null;};
globalThis.setInterval=callback=>{tick=callback;return 2;};
globalThis.clearInterval=()=>{tick=null;};
globalThis.performance={now:()=>clock};
const socket=globalThis.testSocket;socket.readyState=1;socket.onopen();
assert.equal(socket.sent.reasoning_effort,'high','a submitted task keeps its selected effort');
assert.equal(socket.sent.task_mode,'code','a submitted task keeps its selected task mode');
assert.equal(socket.sent.execution_mode,'auto');
assert.ok(!Object.hasOwn(socket.sent,'agent_mode'),'the Agent chooses its execution strategy');
const emit=(event,runId=socket.sent.run_id)=>socket.onmessage({data:JSON.stringify({...event,run_id:runId})});
const meta=inserted.find(node=>node.className==='composer-meta');
const [status,contextMeter]=meta.children;
const conversation=get('conversation');
const assistantMessage=()=>conversation.children[0].children.at(-1);
const reply=()=>assistantMessage().querySelector('.reply-content');
const metrics=()=>reply().children.at(-1);
const duration=()=>metrics().children[0].children.at(-1);
const tokens=()=>metrics().children.at(-1);
assert.equal(contextMeter.hidden,true,'a new chat has no context usage yet');
emit({type:'started',timestamp:'2026-12-01T00:00:00Z'});
assert.equal(metrics().className,'turn-metrics');
assert.match(duration().textContent,/^任务耗时 0\./);
assert.deepEqual(metrics().children.map(node=>node.className),['turn-summary']);
assert.equal(contextMeter.hidden,true);
assert.equal(status.parentNode,meta);
assert.equal(conversation.children.length,1,'the status is outside the conversation');
emit({node:'llm',status:'running',iteration:1});
assert.equal(status.children[1].textContent,'正在等待模型响应…');
emit({type:'model_retry'});
assert.equal(status.children[1].textContent,'模型请求失败，正在重试…');
emit({type:'model_delta',iteration:1,kind:'content',content:'继续处理',timestamp:'2026-12-01T00:00:01Z'});
assert.ok(timer,'a pause after streamed text schedules the waiting indicator');
timer();
assert.doesNotMatch(assistantMessage().innerHTML,/assistant-header|bot-avatar|kkbot/);
const body=reply();
const statusMoves=status.removals;
assert.equal(status.className,'conversation-status is-processing');
assert.equal(status.children[0].className,'conversation-status-icon');
assert.equal(status.children[1].textContent,'正在处理任务…');
assert.equal(body.children.at(-2).className,'run-process');
assert.equal(body.children.at(-2).children[1].children[0].textContent,'模型仍在生成，请稍候…');
assert.deepEqual(metrics().children[0].children.map(node=>node.className),['turn-duration']);
emit({type:'model_delta',iteration:1,kind:'tool_call',content:''});
const updated=reply();
assert.equal(updated.children.at(-2).className,'final-answer','partial calls are not shown as running tools');
const emitUsage=(input_tokens,output_tokens,total_tokens)=>emit({
  type:'model_usage',input_tokens,output_tokens,total_tokens,context_window:256000,
});
emitUsage(9800,200,10000);
assert.equal(tokens().textContent,'↓ 9.8K • ↑ 200 • Σ 10K');
assert.equal(contextMeter.hidden,false);
assert.equal(contextMeter.children[0].textContent,'ctx 9.8K / 256K · 3.83%');
assert.equal(contextMeter.getAttribute('role'),'meter');
assert.equal(contextMeter.getAttribute('aria-valuenow'),'3.83');
assert.equal(contextMeter.style['--context-used'],'3.83%');
emit({type:'tool_start',tool:'bash',call_id:'call-1',arguments:'{}',timestamp:'2026-12-01T00:00:02Z'});
const executing=reply();
assert.equal(executing.children.at(-2).className,'run-process','a complete tool call appears immediately on execution');
assert.equal(meta.children[0],status);
assert.equal(status.removals,statusMoves,'stream updates never detach the processing indicator');
const activeDuration=executing.children.at(-2).children[0].children.at(-1);
clock=900;tick();
assert.equal(activeDuration.textContent,'耗时 0.9 秒','process duration advances even without frames');
assert.equal(duration().textContent,'任务耗时 2.9 秒');
emit({type:'tool_result',tool:'bash',call_id:'call-1',content:{exit_code:0},timestamp:'2026-12-01T00:00:04Z'});
emit({type:'workspace_files',diffs:true,files:[{path:'file.py'}]});
assert.deepEqual(revealedDiffs,[[socket.sent.session_id,socket.sent.run_id]]);
emitUsage(10700,300,11000);
assert.equal(tokens().textContent,'↓ 20.5K • ↑ 500 • Σ 21K');
emit({type:'cancelled',timestamp:'2026-12-01T00:00:06Z'});
assert.equal(tokens().textContent,'↓ 20.5K • ↑ 500 • Σ 21K');
assert.equal(duration().textContent,'任务耗时 6.0 秒');
assert.deepEqual(metrics().children[0].children.map(node=>node.className),['turn-duration']);
assert.equal(contextMeter.children[0].textContent,'ctx 10.7K / 256K · 4.18%');
assert.equal(contextMeter.style['--context-used'],'4.18%');
assert.equal(status.className,'conversation-status','the spinner stops when the task ends');
assert.equal(tick,null,'the duration interval stops when the task ends');
const finalBox=reply().children.find(node=>node.className==='run-process');
assert.equal(finalBox.children[0].children.at(-1).textContent,'耗时 2.0 秒');
assert.equal(finalBox.children[1].children.length,0,'collapsed tools are not constructed during replay');
finalBox.open=true;
finalBox.ontoggle();
assert.equal(finalBox.children[1].children.length,1,'expanding renders the tool on demand');
const previousReply=assistantMessage();
globalThis.setTimeout=originalSetTimeout;globalThis.clearTimeout=originalClearTimeout;
globalThis.setInterval=originalSetInterval;globalThis.clearInterval=originalClearInterval;
globalThis.performance=originalPerformance;

const sessionRows=new Map();
services.sessions.list=async()=>[...sessionRows.values()];
const messages=()=>conversation.children[0].children;
const submit=prompt=>{get('prompt').value=prompt;get('composer').onsubmit({preventDefault(){}});};
const row=id=>get('chat-history').children.find(node=>node.children[0]?.title===sessionRows.get(id)?.title && node.className.startsWith('history-row'));
const rememberRun=title=>{
  const frame=socket.sent;
  sessionRows.set(frame.session_id,{id:frame.session_id,title});
  emit({type:'started'},frame.run_id);
  return frame;
};
submit('next turn');
assert.equal(messages()[1],previousReply,'streaming a new turn preserves the previous message');
emit({type:'cancelled'});
get('task-mode').value='research';
get('execution-mode').value='safe';
get('new-chat').onclick();
assert.equal(get('task-mode').value,'code');
assert.equal(get('execution-mode').value,'auto');
submit('task A');
const a=rememberRun('Session A');
submit('follow-up A');
await new Promise(resolve=>setImmediate(resolve));
assert.ok(row(a.session_id).children.some(node=>node.className==='history-running'));
get('new-chat').onclick();
assert.equal(queue.hidden,true,'new session does not inherit A’s queued tasks');
submit('task B');
const b=rememberRun('Session B');
assert.notEqual(a.session_id,b.session_id);
await new Promise(resolve=>setImmediate(resolve));
await row(a.session_id).children[0].onclick();
assert.equal(messages()[0].children[0].textContent,'task A');
assert.match(queue.children[0].children[0].textContent,/follow-up A/);
await row(b.session_id).children[0].onclick();
assert.equal(messages()[0].children[0].textContent,'task B');
get('model-select').dispatchEvent({type:'run-settings-change',detail:{model_id:'new',reasoning_effort:'low'}});
assert.equal(socket.sent.type,'update_run_settings');
assert.equal(socket.sent.run_id,b.run_id,'changes target the visible session only');
assert.deepEqual(socket.sent.settings,{model_id:'new',reasoning_effort:'low'});
get('execution-mode').value='ask';
get('execution-mode').dispatchEvent({type:'change'});
assert.equal(socket.sent.run_id,b.run_id);
assert.equal(socket.sent.settings.execution_mode,'ask');
get('task-mode').value='research';
get('task-mode').dispatchEvent({type:'change'});
assert.equal(socket.sent.settings.task_mode,'research');
assert.equal(socket.sent.run_id,b.run_id);
emit({type:'workspace_files',diffs:true,files:[{path:'background.py'}]},a.run_id);
assert.equal(revealedDiffs.length,1,'background tasks do not open the sidebar in a different chat');
emit({type:'response',content:'finished A'},a.run_id);
const followup=socket.sent;
assert.equal(followup.session_id,a.session_id,'the pending message starts in A while B is selected');
assert.equal(followup.prompt,'follow-up A');
assert.equal(messages()[0].children[0].textContent,'task B');
assert.equal(status.children[1].textContent,'正在处理任务…');
const stopButton=inserted.find(node=>node.className==='stop-run');
emit({type:'model_retry'},b.run_id);
assert.equal(status.children[1].textContent,'模型请求失败，正在重试…');
emit({type:'model_usage'},b.run_id);
assert.equal(status.children[1].textContent,'正在处理任务…','non-streaming recovery clears the retry status');
assert.deepEqual(metrics().children.map(node=>node.className),['turn-summary'],'an empty usage event creates no token row');
stopButton.onclick();
assert.deepEqual(socket.sent,{type:'cancel',run_id:b.run_id});
emit({type:'cancelled'},b.run_id);
emit({type:'response',content:'finished follow-up'},followup.run_id);
await new Promise(resolve=>setImmediate(resolve));
assert.equal(row(a.session_id).children.some(node=>node.className==='history-running'),false);

services.sessions.get=async id=>({id,runs:[{
  prompt:'历史任务',status:'completed',task_mode:'research',
  events:[{type:'started',execution_mode:'safe'},{type:'response',content:'历史回复'}],
}]});
await row(a.session_id).children[0].onclick();
assert.equal(get('task-mode').value,'research');
assert.equal(get('execution-mode').value,'safe');
const finalReply='## 最终回复\n\n完整内容';
submit('test copy');
emit({type:'started'});
emit({type:'model_delta',kind:'content',iteration:1,content:'中间内容'});
assert.deepEqual(metrics().children[0].children.map(node=>node.className),['turn-duration']);
emit({type:'response',content:finalReply});
assert.deepEqual(metrics().children.map(node=>node.className),['turn-summary']);
assert.deepEqual(metrics().children[0].children.map(node=>node.className),['turn-copy','turn-duration']);
const clipboard=[];
Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>clipboard.push(text)}});
const copy=metrics().children[0].children[0];
assert.match(copy.innerHTML,/icons\.svg#copy/);
assert.equal(copy.getAttribute('aria-label'),'复制最终回复');
await copy.onclick();
assert.deepEqual(clipboard,[finalReply]);
assert.match(copy.innerHTML,/icons\.svg#check/);
assert.equal(copy.getAttribute('aria-label'),'已复制');
delete navigator.clipboard;

const storedId='chat-before-refresh';
globalThis.sessionStorage={getItem:()=>storedId,setItem(){},removeItem(){}};
services.sessions.get=async id=>{
  assert.equal(id,storedId);
  return {id,runs:[{id:'running',live:true,status:'running',prompt:'before refresh',agent_mode:'plan',
    events:[{type:'started',timestamp:new Date().toISOString(),event_seq:42}]}]};
};
apply({get:name=>services[name],provide:(name, service)=>{services[name]=service;},onDispose(){}});
await new Promise(resolve=>setImmediate(resolve));
assert.deepEqual(socket.sent,{type:'resume',run_id:'running',session_id:storedId,after:42});
emit({type:'attached',status:'running'});
emit({type:'error',event_seq:43,message:'test complete'});

let receivedCommand;
let finishCompact;
services.sessions.command=(...args)=>{
  receivedCommand=args;
  return new Promise(resolve=>{finishCompact=resolve;});
};
const lastChatFrame=socket.sent;
get('prompt').value=' ／ＣＯＭＰＡＣＴ  extra ';
get('composer').onsubmit({preventDefault(){}});
assert.equal(receivedCommand,undefined,'command arguments are rejected before any request');
assert.equal(socket.sent,lastChatFrame);
get('prompt').value='／ＣＯＭＰＡＣＴ';
get('composer').onsubmit({preventDefault(){}});
assert.equal(receivedCommand[0],'compact');
assert.equal(get('prompt').value,'','a dispatched shortcut is removed from the composer immediately');
assert.equal(socket.sent,lastChatFrame,'compact uses the command endpoint and skips the chat socket');
const commandStatus=inserted.findLast(node=>node.className==='composer-meta').children[0];
receivedCommand[3]({phase:'summarizing',completed:1,total:3});
assert.equal(commandStatus.children[2].value,1);
assert.equal(commandStatus.children[2].max,3);
assert.match(commandStatus.children[1].textContent,/正在压缩第 2\/3 批/);
receivedCommand[3]({phase:'retrying',completed:1,total:3});
assert.equal(commandStatus.children[2].value,1);
assert.match(commandStatus.children[1].textContent,/第 2\/3 批摘要达到输出上限，正在重试/);
const commandMeter=inserted.findLast(node=>node.className==='composer-meta').children[1];
finishCompact({message:'已压缩会话上下文',before_tokens:2000,after_tokens:100,
  context_estimate:{tokens:100,through_run:7}});
await new Promise(resolve=>setImmediate(resolve));
assert.equal(commandStatus.children[2].hidden,true);
// 压缩只写检查点，不会新增 model_usage 事件；上下文占用条必须立刻换成估算值。
assert.equal(commandMeter.hidden,false);
assert.match(commandMeter.children[0].textContent,/^ctx 100 \/ /);
assert.match(commandMeter.title,/压缩后的上下文估算.*下一次对话后/);
