import {createControls} from './composer.js';
import {parseSuggestion} from './changes.js';
import {resumeRun, startRun, updateRunSettings} from '../../transport.js';
import {setupConfirmation} from '../chat/confirmation.js';
import {button, element, icon} from './ui.js';

const terminal = ['response', 'error', 'cancelled', 'interrupted'];

export function createAgent({project, template, prepare, insert, changes, renderer, runOptions, previewService, signal}) {
  const pane = element('aside', 'creation-agent');
  pane.id = 'creation-agent-' + project.id;
  pane.setAttribute('aria-label', 'KKBot 项目对话');
  const header = element('header', 'creation-agent-header');
  const close = button('', 'creation-icon', 'panel-left');
  close.setAttribute('aria-label', '收起对话');
  const context = element('details', 'creation-context');
  const summary = element('summary');
  summary.append(icon('layers'), '已关联当前项目', icon('chevron-down'));
  const info = element('p');
  context.ontoggle = () => {
    info.textContent = project.title + ' · ' + template.label + '模板';
  };
  context.append(summary, info, element('small', '', '工作目录 · creation/' + project.id),
    element('small', '', '发送时同步项目笔记、草图和所选附件'));
  close.title = '收起对话';
  close.setAttribute('aria-controls', pane.id);
  header.append(close, context);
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
  let confirmed = {};
  const composer = createControls(runOptions, signal, changes => {
    if (!cancel) return;
    if (updateRunSettings(cancel.runId, changes)) {
      status.textContent = '正在更新任务设置…';
    } else {
      composer.sync(confirmed);
      status.textContent = '任务正在停止，设置未更新';
    }
  });

  function readSettings(event) {
    if (!['started', 'queued', 'run_settings_changed'].includes(event.type)) return;
    for (const key of ['task_mode', 'execution_mode', 'model_id']) {
      if (Object.hasOwn(event, key)) confirmed[key] = event[key];
    }
  }
  const {controls, files, drafts, stop, send} = composer;
  form.append(status, drafts, prompt, files, controls);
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
    send.hidden = Boolean(cancel);
    drafts.inert = controls.inert = preparing || loading;
    files.disabled = preparing;
  }

  function scroll() { thread.scrollTop = thread.scrollHeight; }

  function addTurn(question, runId) {
    starters.hidden = true;
    const turn = element('article', 'creation-turn');
    const answer = element('div', 'creation-answer');
    const files = element('div', 'creation-files');
    const display = question.replace(/\n\n附件文件路径：\n((?:- [^\n]+\n?)+)$/, (_, paths) =>
      '\n' + paths.trim().split('\n').map(path => '📎 ' + path.split('/').at(-1)).join('\n'));
    turn.append(element('p', 'creation-question', display), answer, files);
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
        const proposal = parseSuggestion(event.content, template);
        answer.innerHTML = renderer.render(proposal ? proposal.summary : event.content);
        if (proposal) {
          answer.append(changes.card(proposal));
        } else if (event.content?.trim()) {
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
      readSettings(event);
      if (['queued', 'started', 'run_settings_changed', 'run_settings_error'].includes(event.type)) {
        composer.sync({...confirmed, ...cancel?.pendingSettings()});
      }
      if (event.type === 'run_settings_changed' && !cancel?.pendingSettings()) status.textContent = '任务设置已更新';
      if (event.type === 'run_settings_error') status.textContent = event.message || '任务设置更新失败';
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
      const response = await fetch('/api/sessions/' + project.session_id + '?view=chat', {signal});
      if (response.status === 404) return;
      if (!response.ok) throw new Error('读取项目对话失败。');
      const {runs} = await response.json();
      if (disposed) return;
      for (const run of runs) {
        const turn = addTurn(run.prompt, run.id);
        for (const event of run.events) turn.renderEvent(event);
        if (run.live) {
          confirmed = {task_mode: run.task_mode, model_id: run.model_id};
          for (const event of run.events) readSettings(event);
          composer.sync(confirmed);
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
    const message = prompt.value.trim();
    if ((!message && !composer.attachments.length) || send.disabled) return;
    preparing = true;
    prompt.readOnly = true;
    status.textContent = '正在准备项目资料…';
    update();
    try {
      const {question, options} = await composer.compose(message);
      const creation = await prepare();
      if (disposed) return;
      const turn = addTurn(question);
      turn.answer.textContent = '正在等待回复…';
      confirmed = {...options};
      cancel = startRun(question, [], turn.onEvent, project.session_id, {...options, workdir: '', creation});
      composer.clear();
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
  return {pane, close, syncConfirmation, focus: () => { syncConfirmation(); scroll(); if (!waiting.size) prompt.focus(); }};
}
