import {resumeRun, startRun} from '../../transport.js';
import {setupConfirmation} from '../chat/confirmation.js';
import {button, element, icon} from './ui.js';

const terminal = ['response', 'error', 'cancelled', 'interrupted'];

export function createAgent({project, template, prepare, insert, renderer, runOptions, previewService, signal}) {
  const pane = element('aside', 'creation-agent');
  pane.id = 'creation-agent-' + project.id;
  pane.setAttribute('aria-label', '项目 Agent');
  const header = element('header', 'creation-agent-header');
  const identity = element('div');
  identity.append(element('h2', '', 'kkbot Agent'), element('p', '', '自动附带当前项目的笔记和草图'));
  const close = button('收起', 'rail-page-action');
  header.append(identity, close);
  const previewBody = element('div', 'creation-preview');
  previewBody.hidden = true;
  const thread = element('div', 'creation-thread');
  thread.setAttribute('role', 'log');
  thread.setAttribute('aria-label', '项目对话');
  const starters = element('div', 'creation-starters');
  for (const example of template.prompts) {
    const starter = button(example);
    starter.onclick = () => { prompt.value = example; prompt.focus(); };
    starters.append(starter);
  }
  thread.append(starters);
  const status = element('p', 'creation-agent-status');
  status.setAttribute('role', 'status');
  const form = element('form', 'creation-agent-form');
  const prompt = element('textarea');
  prompt.rows = 3;
  prompt.maxLength = 4000;
  prompt.placeholder = '聊聊灵感，或请 kkbot 把素材整理成初稿…';
  prompt.setAttribute('aria-label', '发给 kkbot 的问题');
  const controls = element('div', 'creation-agent-controls');
  const stop = button('停止', 'rail-page-action', 'square');
  const send = button('发送', 'rail-page-action creation-primary', 'arrow-up');
  send.type = 'submit';
  controls.append(stop, send);
  form.append(status, prompt, controls);
  pane.append(header, previewBody, thread, form);

  const confirmation = setupConfirmation(form, 'creation-confirm-' + project.id);
  const preview = previewService.attach({openApp() {
    previewBody.hidden = false;
    return {panel: pane, body: previewBody, signal};
  }});
  const waiting = new Map();
  let cancel;
  let preparing = false;
  let loading = true;
  let disposed = false;

  function update() {
    send.disabled = loading || preparing || Boolean(cancel);
    stop.hidden = !cancel;
  }

  function scroll() { thread.scrollTop = thread.scrollHeight; }

  function addTurn(question, runId) {
    starters.hidden = true;
    const turn = element('article', 'creation-turn');
    const answer = element('div', 'creation-answer');
    const files = element('div', 'creation-files');
    turn.append(element('p', 'creation-question', question), answer, files);
    thread.append(turn);
    let text = '';
    let records = [];

    function renderFiles() {
      files.replaceChildren();
      for (const file of records.filter(file => file.version)) {
        const link = element('a', '', file.path);
        link.href = '/api/sessions/' + project.session_id + '/runs/' + runId + '/file?' +
          new URLSearchParams({path: file.path});
        link.append(icon('download'));
        files.append(link);
      }
    }

    function renderEvent(event) {
      if (event.type === 'model_delta' && event.kind === 'content') {
        text += event.content;
        answer.textContent = text;
      } else if (event.type === 'model_retry') {
        answer.textContent = text = '';
      } else if (event.type === 'workspace_files') {
        runId ||= event.run_id;
        records = event.files;
        renderFiles();
      } else if (event.type === 'response') {
        runId ||= event.run_id;
        answer.innerHTML = renderer.render(event.content);
        if (event.content?.trim()) {
          const add = button('加入笔记', 'rail-page-action', 'plus');
          add.onclick = () => insert(event.content);
          answer.append(add);
        }
      } else if (terminal.includes(event.type)) {
        answer.textContent = event.message || (event.type === 'cancelled' ? '已停止回复。' : '回复已中断。');
      }
      if (event.type === 'approval_request' || event.type === 'user_question') {
        waiting.set(event.request_id, {...event, run_id: event.run_id || runId});
      }
      if (event.type === 'approval_resolved' || event.type === 'user_question_resolved') waiting.delete(event.request_id);
    }

    function onEvent(event) {
      if (disposed) return;
      renderEvent(event);
      if (event.type === 'started') status.textContent = '正在生成…';
      if (event.type === 'queued') status.textContent = '正在排队…';
      if (event.node === 'llm' && event.status === 'running') status.textContent = '正在等待模型响应…';
      if (event.type === 'model_retry') status.textContent = '模型请求失败，正在重试…';
      if (event.type === 'model_delta' || event.type === 'model_usage') status.textContent = '正在生成…';
      if (event.type === 'tool_start') status.textContent = '正在使用 ' + event.tool;
      if (event.type === 'reconnecting') status.textContent = '正在重新连接…';
      if (event.type === 'attached') confirmation.reconnected(event.run_id);
      if (event.type === 'approval_error' || event.type === 'user_answer_error') confirmation.error(event);
      if (event.type === 'app_preview_request') preview.run(event, () => !pane.closest('[hidden]'));
      if (event.type === 'app_preview_cancel') preview.cancel(event.request_id);
      if (terminal.includes(event.type)) {
        preview.cancelRun(event.run_id || runId);
        cancel = null;
        waiting.clear();
        status.textContent = '';
      }
      syncConfirmation();
      update();
      scroll();
    }
    return {renderEvent, onEvent, answer};
  }

  function syncConfirmation() {
    const event = waiting.values().next().value;
    if (event && !pane.closest('[hidden]')) confirmation.show(event);
    else confirmation.hide();
  }

  async function restore() {
    try {
      const response = await fetch('/api/sessions/' + project.session_id, {signal});
      if (response.status === 404) return;
      if (!response.ok) throw new Error('读取项目对话失败。');
      const {runs} = await response.json();
      if (disposed) return;
      for (const run of runs) {
        const turn = addTurn(run.prompt, run.id);
        for (const event of run.events) turn.renderEvent(event);
        if (run.live) {
          cancel = resumeRun(project.session_id, run.id, run.events.at(-1)?.event_seq || 0, turn.onEvent);
          status.textContent = '正在恢复对话…';
          syncConfirmation();
        } else {
          if (!run.events.some(event => terminal.includes(event.type))) {
            turn.answer.textContent = '回复已中断。';
          }
          waiting.clear();
        }
      }
      scroll();
    } catch (error) {
      if (!disposed) status.textContent = error.message;
    } finally {
      loading = false;
      update();
    }
  }

  thread.addEventListener('click', async event => {
    const control = event.target.closest('.code .copy');
    if (!control) return;
    try {
      await navigator.clipboard.writeText(control.closest('.code').querySelector('pre').textContent);
      control.textContent = '已复制';
    } catch {
      control.textContent = '请手动复制';
    }
  }, {signal});
  stop.onclick = () => cancel?.();
  form.onsubmit = async event => {
    event.preventDefault();
    const question = prompt.value.trim();
    if (!question || send.disabled) return;
    preparing = true;
    prompt.readOnly = true;
    status.textContent = '正在准备项目资料…';
    update();
    try {
      const creation = await prepare();
      if (disposed) return;
      const turn = addTurn(question);
      turn.answer.textContent = '正在等待回复…';
      const options = runOptions();
      cancel = startRun(question, [], turn.onEvent, project.session_id, {...options, workdir: '', creation});
      prompt.value = '';
      scroll();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      preparing = false;
      prompt.readOnly = false;
      update();
    }
  };
  signal.addEventListener('abort', () => {
    disposed = true;
    confirmation.dispose();
    preview.dispose();
  }, {once: true});
  update();
  restore();
  return {pane, close, syncConfirmation, focus: () => { syncConfirmation(); if (!waiting.size) prompt.focus(); }};
}
