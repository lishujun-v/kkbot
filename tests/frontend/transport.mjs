import assert from 'node:assert/strict';

class FakeSocket {
  static OPEN = 1;
  static instances = [];
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; FakeSocket.instances.push(this); }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.readyState = 3; this.onclose?.(); }
  open() { this.readyState = FakeSocket.OPEN; this.onopen(); }
  receive(event) { this.onmessage({data: JSON.stringify(event)}); }
}
globalThis.WebSocket = FakeSocket;
globalThis.location = {protocol: 'http:', host: '127.0.0.1:8765'};
const {startRun, resumeRun, answerQuestion, updateRunSettings} = await import('../../kkbot/webui/transport.js');
const events = [];
startRun('hello', [], event => events.push(event), 'session');
const socket = FakeSocket.instances[0];
assert.equal(socket.url, 'ws://127.0.0.1:8765/api/ws');
socket.open();
const first = socket.sent[0].run_id;
socket.receive({run_id: first, type: 'tool_result', content: 'ok'});
socket.receive({run_id: first, type: 'response', content: 'done'});
assert.deepEqual(events.map(event => event.type), ['tool_result', 'response']);
startRun('second', [], () => { throw new Error('render failure'); }, 'session');
const second = socket.sent[1].run_id;
assert.throws(() => socket.receive({run_id: second, type: 'node', node: 'llm'}), /render failure/);
assert.equal(socket.readyState, FakeSocket.OPEN, 'a rendering failure is not a malformed frame');
assert.throws(() => socket.receive({run_id: second, type:'response'}), /render failure/);

const resumed = [];
const stop = resumeRun('session', 'running', 15, event => resumed.push(event.type));
assert.deepEqual(socket.sent.at(-1), {type:'resume', run_id:'running', session_id:'session', after:15});
socket.receive({run_id:'running', type:'model_delta', event_seq:15});
socket.receive({run_id:'running', type:'attached', status:'running'});
socket.receive({run_id:'running', type:'model_delta', event_seq:16});
socket.close();
stop();
await new Promise(resolve => setTimeout(resolve, 550));
const reconnected = FakeSocket.instances.at(-1);
assert.notEqual(reconnected, socket);
reconnected.open();
assert.deepEqual(reconnected.sent[0], {type:'resume', run_id:'running', session_id:'session', after:16});
assert.equal(answerQuestion('running', 'question', 'answer'), false);
reconnected.receive({run_id:'running', type:'attached', status:'running'});
assert.deepEqual(reconnected.sent[1], {type:'cancel', run_id:'running'});
reconnected.receive({run_id:'running', type:'cancelled', event_seq:17});
assert.deepEqual(resumed, ['attached', 'model_delta', 'reconnecting', 'attached', 'cancelled']);

const firstSession = [], secondSession = [];
startRun('A', [], event => firstSession.push(event.type), 'chat-a');
const a = reconnected.sent.at(-1).run_id;
startRun('B', [], event => secondSession.push(event.type), 'chat-b');
const b = reconnected.sent.at(-1).run_id;
reconnected.receive({type:'started', run_id:a, event_seq:12});
reconnected.receive({type:'started', run_id:b, event_seq:18});
assert.equal(answerQuestion(a, 'a-question', 'answer'), true);
assert.equal(reconnected.sent.at(-1).run_id, a);
reconnected.close();
assert.equal(updateRunSettings(a, {model_id:'new-profile', reasoning_effort:'high'}), true);
assert.equal(updateRunSettings(a, {execution_mode:'ask'}), true);
await new Promise(resolve => setTimeout(resolve, 550));
const multiplexed = FakeSocket.instances.at(-1);
multiplexed.open();
assert.deepEqual(multiplexed.sent, [
  {type:'resume', run_id:a, session_id:'chat-a', after:12},
  {type:'resume', run_id:b, session_id:'chat-b', after:18},
]);
multiplexed.receive({type:'attached',run_id:a,status:'running'});
const update = multiplexed.sent.at(-1);
assert.equal(update.type,'update_run_settings');
assert.equal(update.run_id,a);
assert.deepEqual(update.settings,{model_id:'new-profile',reasoning_effort:'high',execution_mode:'ask'});
multiplexed.receive({type:'run_settings_changed',run_id:a,request_id:update.request_id,event_seq:13});
multiplexed.receive({type:'response', run_id:b, event_seq:19});
multiplexed.receive({type:'tool_result', run_id:a, event_seq:14});
multiplexed.receive({type:'response', run_id:a, event_seq:15});
assert.equal(updateRunSettings(a,{execution_mode:'safe'}),false);
assert.deepEqual(firstSession, ['started','reconnecting','attached','run_settings_changed','tool_result','response']);
assert.deepEqual(secondSession, ['started','reconnecting','response']);
