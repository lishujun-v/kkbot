import {answerQuestion, decideApproval} from '../../transport.js';

export function setupConfirmation(composer, prefix = 'confirmation') {
  const card = document.createElement('form');
  card.className = 'approval-card';
  card.hidden = true;
  card.noValidate = true;
  card.setAttribute('aria-labelledby', prefix + '-title');
  card.innerHTML = `
    <div class="confirmation-content">
      <div class="confirmation-heading">
        <span class="confirmation-icon" aria-hidden="true"><svg class="ui-icon"><use></use></svg></span>
        <h2 id="${prefix}-title" tabindex="-1"></h2>
      </div>
      <p id="${prefix}-prompt" class="confirmation-prompt"></p>
      <div class="question-fields" role="group" aria-labelledby="${prefix}-prompt"></div>
      <div class="confirmation-command" hidden>
        <pre aria-label="工具与调用参数" tabindex="0"><code></code></pre>
        <p class="confirmation-workdir"><span>工作目录</span> <code></code></p>
      </div>
      <p class="confirmation-error" role="alert" hidden></p>
    </div>
    <div class="confirmation-footer">
      <span class="confirmation-scope" hidden>仅对本次执行生效</span>
      <div class="confirmation-actions">
        <button type="button" data-decision="deny" hidden>拒绝</button>
        <button type="submit" data-decision="allow"></button>
      </div>
    </div>`;
  composer.before(card);
  const find = selector => card.querySelector(selector);
  const content = find('.confirmation-content');
  const title = find('h2'), prompt = find('.confirmation-prompt');
  const icon = find('use'), fields = find('.question-fields');
  const command = find('.confirmation-command'), scope = find('.confirmation-scope');
  const error = find('.confirmation-error'), deny = find('[data-decision=deny]');
  const submit = find('[type=submit]');
  let request = null;
  let buttonLabel = '';

  function showError(message = '') {
    error.textContent = message;
    error.hidden = !message;
  }

  function setPending(pending) {
    submit.disabled = pending;
    deny.disabled = pending;
    submit.textContent = pending ? '正在提交…' : buttonLabel;
  }

  function hide() {
    if (!request) return;
    const hadFocus = card.contains(document.activeElement);
    request = null;
    card.hidden = true;
    fields.replaceChildren();
    showError();
    if (hadFocus) composer.querySelector('#prompt')?.focus({preventScroll: true});
  }

  function show(event) {
    if (request?.request_id === event.request_id) return;
    request = event;
    fields.replaceChildren();
    content.scrollTop = 0;
    showError();
    const approval = event.type === 'approval_request';
    const kind = event.question_type;
    const freeText = kind === 'text';
    card.dataset.kind = approval ? 'approval' : kind;
    icon.setAttribute('href', `/assets/icons.svg#${approval ? 'shield-check' : 'message-square'}`);
    title.textContent = approval ? '请求执行工具' : freeText ? '需要你补充' : '需要你确认';
    prompt.textContent = approval ? event.justification || '请确认是否允许这次工具调用。' : event.question;
    fields.hidden = approval;
    command.hidden = scope.hidden = deny.hidden = !approval;
    buttonLabel = approval ? '允许本次执行' : freeText ? '提交回答' : '提交选择';

    if (approval) {
      command.querySelector('pre code').textContent = event.command;
      command.querySelector('.confirmation-workdir code').textContent = event.workdir;
    } else if (freeText) {
      const input = document.createElement('textarea');
      input.name = 'answer';
      input.rows = 2;
      input.maxLength = 4000;
      input.placeholder = event.placeholder || '输入你的回答';
      input.setAttribute('aria-labelledby', prompt.id);
      fields.append(input);
    } else if (kind === 'select') {
      const select = document.createElement('select');
      select.name = 'answer';
      select.setAttribute('aria-labelledby', prompt.id);
      const placeholder = new Option('请选择', '', true, true);
      placeholder.disabled = true;
      select.add(placeholder);
      for (const value of event.options || []) select.add(new Option(value, value));
      fields.append(select);
    } else {
      for (const value of event.options || []) {
        const label = document.createElement('label');
        label.className = 'question-option';
        const input = document.createElement('input');
        input.type = kind === 'multiple_choice' ? 'checkbox' : 'radio';
        input.name = 'answer';
        input.value = value;
        const text = document.createElement('span');
        text.textContent = value;
        label.append(input, text);
        fields.append(label);
      }
    }
    setPending(false);
    card.hidden = false;
    (approval ? title : fields.querySelector('[name=answer]') || title).focus({preventScroll: true});
  }

  function respond(approved) {
    if (!request || submit.disabled) return;
    const {run_id, request_id, type, question_type} = request;
    if (type === 'approval_request') {
      if (!decideApproval(run_id, request_id, approved)) {
        showError('授权发送失败，请检查连接后重试。');
        return;
      }
    } else {
      const values = new FormData(card).getAll('answer');
      let answer = values[0];
      if (question_type === 'text') answer = answer?.trim();
      if (question_type === 'multiple_choice') answer = values;
      if (question_type === 'multiple_choice' ? !values.length : !answer) {
        showError(question_type === 'text' ? '请先填写回答。' : '请先选择一个选项。');
        fields.querySelector('[name=answer]')?.focus({preventScroll: true});
        return;
      }
      if (!answerQuestion(run_id, request_id, answer)) {
        showError('回答发送失败，请检查连接后重试。');
        return;
      }
    }
    showError();
    setPending(true);
  }

  deny.onclick = () => respond(false);
  fields.oninput = () => {
    if (!submit.disabled) showError();
  };
  card.onsubmit = event => {
    event.preventDefault();
    respond(true);
  };
  return {
    show,
    hide,
    error(event) {
      if (request?.request_id !== event.request_id) return;
      setPending(false);
      showError(event.message);
    },
    reconnected(runId) {
      if (request?.run_id === runId && submit.disabled) setPending(false);
    },
    dispose: () => card.remove(),
  };
}
