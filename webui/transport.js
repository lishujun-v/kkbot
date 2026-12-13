// One connection multiplexes server-owned runs. Each run resumes from its own cursor.
let socket = null, retry = null, retries = 0;
const active = new Map();
const terminal = new Set(['response', 'error', 'cancelled', 'interrupted']);

function sendControl(type, runId, data = {}) {
  if (!active.get(runId)?.ready || socket?.readyState !== WebSocket.OPEN) return false;
  socket.send(JSON.stringify({type, run_id:runId, ...data}));
  return true;
}

export function sendAppPreviewResult(runId, requestId, result) {
  return sendControl('app_preview_result', runId, {request_id:requestId, result});
}

export function decideApproval(runId, requestId, approved) {
  return sendControl('approval_decision', runId, {request_id:requestId, approved});
}

export function answerQuestion(runId, requestId, answer) {
  return sendControl('user_answer', runId, {request_id:requestId, answer});
}

function sendRunSettings(run) {
  const pending = run.settings;
  if (pending && !run.stopping) {
    sendControl('update_run_settings', run.id, {request_id:pending.id, settings:pending.values});
  }
}

export function updateRunSettings(runId, changes) {
  const run = active.get(runId);
  if (!run || run.stopping) return false;
  if (run.payload) {
    Object.assign(run.payload, changes);
    return true;
  }
  const id = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
  run.settings = {id, values:{...run.settings?.values, ...changes}};
  sendRunSettings(run);
  return true;
}

function subscribe(run) {
  const payload = run.payload ?? {
    type:'resume', run_id:run.id, session_id:run.sessionId, after:run.cursor
  };
  socket.send(JSON.stringify(payload));
  run.ready = payload.type === 'run';
  run.payload = null;
}

function connect() {
  if (socket || !active.size) return;
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const connection = new WebSocket(`${scheme}//${location.host}/api/ws`);
  socket = connection;
  connection.onopen = () => {
    if (socket !== connection) return;
    for (const run of active.values()) subscribe(run);
  };
  connection.onmessage = ({data}) => {
    let event;
    try { event = JSON.parse(data); }
    catch (_) { connection.close(); return; }
    const run = active.get(event?.run_id);
    if (socket !== connection || !run) return;
    if (Number.isSafeInteger(event.event_seq)) {
      if (event.event_seq <= run.cursor) return;
      run.cursor = event.event_seq;
    }
    if (event.node) event.type = 'node';
    if (event.type === 'run_settings_changed' || event.type === 'run_settings_error') {
      if (run.settings?.id === event.request_id) run.settings = null;
      else if (event.type === 'run_settings_error') return;
    }
    if (event.type === 'attached') {
      run.ready = true;
      if (run.stopping) sendControl('cancel', run.id);
      else sendRunSettings(run);
    }
    retries = 0;
    if (terminal.has(event.type)) active.delete(run.id);
    run.onEvent(event);
  };
  connection.onclose = () => {
    if (socket !== connection) return;
    socket = null;
    for (const run of [...active.values()]) {
      run.ready = false;
      if (!run.sessionId && !run.payload) {
        active.delete(run.id);
        run.onEvent({type:'error', message:'连接提前结束，请重试'});
      } else {
        run.onEvent({type:'reconnecting'});
      }
    }
    if (active.size && !socket) {
      retry = setTimeout(() => {
        retry = null;
        connect();
      }, Math.min(500 * 2 ** retries++, 5000));
    }
  };
}

function follow(run) {
  active.set(run.id, run);
  if (socket?.readyState === WebSocket.OPEN) subscribe(run);
  else if (retry === null) connect();

  const stop = () => {
    if (active.get(run.id) !== run) return;
    if (run.payload) {
      active.delete(run.id);
      if (!active.size) {
        clearTimeout(retry);
        retry = null;
      }
      run.onEvent({type:'cancelled'});
      return;
    }
    run.stopping = true;
    sendControl('cancel', run.id);
  };
  stop.runId = run.id;
  stop.pendingSettings = () => run.settings?.values;
  return stop;
}

export function startRun(prompt, history, onEvent, sessionId, options = {}) {
  const id = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return follow({id, sessionId, onEvent, cursor:0,
    payload:{type:'run', run_id:id, session_id:sessionId, prompt, history, ...options}});
}

export function resumeRun(sessionId, id, cursor, onEvent) {
  return follow({id, sessionId, onEvent, cursor});
}
