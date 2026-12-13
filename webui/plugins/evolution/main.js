import {element, icon} from '../workbench/dom.js';

export const name = 'evolution';
export const inject = ['navigation.ui'];

const API = '/api/evolution';
const statusNames = {
  selecting: '待选目标', planned: '已拆解', queued: '待执行', running: '运行中', waiting: '待处理', suggested: 'KKBot 建议',
  review: '待验收', accepted: '已提交', rejected: '已撤销', reverted: '已回退',
  done: '已完成', failed: '失败', cancelled: '已停止', interrupted: '已中断',
};
const actionNames = {started: '开始执行', tool_start: '工具调用', tool_result: '工具结果',
  model_retry: '模型重试', error: '执行失败', cancelled: '已停止', interrupted: '执行中断', response: '任务输出',
  approval_request: '等待授权', approval_resolved: '授权已处理', user_question: '等待补充',
  user_question_resolved: '已收到回答', code_workflow_selected: '执行流程',
  code_command_evidence: '命令验证', workspace_files: '记录工作区改动'};
const time = new Intl.DateTimeFormat('zh-CN', {timeStyle: 'medium'});
const date = new Intl.DateTimeFormat('zh-CN', {dateStyle: 'short', timeStyle: 'short'});

function button(label, click, className = '', glyph) {
  const control = element('button', 'evolution-button ' + className);
  control.type = 'button';
  if (glyph) control.innerHTML = icon(glyph);
  control.append(label);
  control.onclick = click;
  return control;
}

function badge(status) {
  return element('span', 'evolution-status evolution-' + status, statusNames[status] || status);
}

async function request(path = '', method = 'GET', body = {}) {
  const response = await fetch(API + path, {method, cache: 'no-store',
    ...(method === 'GET' ? {} : {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '操作失败');
  return result;
}

function link(label, url, external = false) {
  const anchor = element('a', 'evolution-link', label);
  anchor.href = url;
  if (external) {
    anchor.target = '_blank';
    anchor.rel = 'noopener';
  }
  return anchor;
}

function labeled(label, control) {
  const container = element('label', 'evolution-field', label);
  container.append(control);
  return container;
}

function textField(tag, limit) {
  const control = element(tag);
  control.maxLength = limit;
  return control;
}

function choices(entries) {
  const select = element('select');
  for (const [value, label] of entries) {
    const option = element('option', '', label);
    option.value = value;
    select.append(option);
  }
  return select;
}

function eventLine(event) {
  const item = element('details', 'evolution-event');
  const heading = element('summary');
  heading.append(element('time', '', time.format(new Date(event.timestamp))),
    element('strong', '', actionNames[event.type] || '执行阶段'),
    element('span', '', event.tool || event.node || event.command?.slice(0, 130) ||
      event.message?.slice(0, 130) || event.title || ''));
  const raw = element('pre', 'evolution-pre', JSON.stringify(
    { ...event, timestamp: undefined, event_seq: undefined }, null, 2));
  item.append(heading, raw);
  if (event.type === 'tool_result' && event.tool === 'evolution_validate' &&
      event.content?.screenshot?.startsWith(API + '/')) {
    item.append(link('查看验证截图', event.content.screenshot, true));
  }
  return item;
}

export function apply(ctx) {
  const nav = ctx.get('navigation.ui');
  const panel = element('section', 'rail-page evolution-page');
  panel.setAttribute('aria-label', '自我进化');
  const controls = element('div', 'evolution-controls');
  const auto = element('input');
  auto.type = 'checkbox';
  auto.disabled = true;
  auto.setAttribute('role', 'switch');
  auto.onchange = () => {
    const enabled = auto.checked;
    return act(() => request('/preferences', 'PUT', {enabled, paused: false}));
  };
  const autoLabel = element('label', 'evolution-switch');
  autoLabel.append(auto, '自动执行');
  const pause = button('暂停领单', () => act(() => request('/preferences', 'PUT', {paused: !board.preferences.paused})));
  const add = button('新建任务', () => newTask(), '', 'plus');
  pause.disabled = add.disabled = true;
  controls.append(autoLabel, pause, add);
  const header = element('header', 'rail-page-heading');
  header.append(element('h1', '', '自我进化'), controls);
  const notice = element('p', 'evolution-notice');
  notice.setAttribute('role', 'status');
  const layout = element('div', 'evolution-layout');
  const queue = element('section', 'evolution-queue');
  const detail = element('section', 'evolution-detail');
  queue.setAttribute('aria-label', '任务队列');
  detail.setAttribute('aria-label', '任务详情');
  layout.append(queue, detail);
  const dialog = element('dialog', 'evolution-dialog');
  panel.append(header, notice, layout, dialog);

  let board, record, selected, version, tab, attemptId, dragging, busy, timer, indicators;
  let visible = false, compactDetail = false, requestIndex = 0, queueKey, detailKey;
  const events = new Map();
  const picked = new Set();
  const tabs = [['overview', '概览'], ['trace', '执行轨迹'], ['versions', '版本'], ['artifacts', '产物']];

  function locationSelection() {
    const [, id, number] = location.hash.split('/');
    return [id === 'new' ? null : id, Number(number) || null];
  }

  function render(force = false) {
    if (!board || !visible) return;
    auto.checked = board.preferences.enabled && !board.preferences.paused;
    auto.disabled = !!busy || board.preview;
    pause.disabled = !!busy || !board.preferences.enabled || board.preview;
    pause.textContent = board.preferences.paused ? '恢复领单' : '暂停领单';
    add.disabled = !!busy || board.preview;
    layout.classList.toggle('show-detail', compactDetail);
    const taskKey = JSON.stringify([selected, board.tasks.map(({id, status, message, version_count}) => [id, status, message, version_count])]);
    if ((!dragging && taskKey !== queueKey) || force) {
      queueKey = taskKey;
      renderQueue();
    }
    const currentAttempt = record && getAttempt();
    const count = events.get(currentAttempt?.id)?.length || 0;
    const key = JSON.stringify([record, version, tab, currentAttempt?.id, count, busy]);
    if (key !== detailKey || force) {
      detailKey = key;
      renderDetail();
    }
  }

  function renderQueue() {
    const groups = [
      ['运行中', row => row.status === 'running'],
      ['待分析方向', row => row.status === 'queued' && row.kind === 'code' && !row.direction && !row.parent_version],
      ['待选目标', row => row.status === 'selecting'],
      ['待优化目标队列', row => row.status === 'queued' && (row.direction || row.parent_version)],
      ['待执行', row => row.status === 'queued' && row.kind === 'general'],
      ['待处理', row => ['waiting','suggested'].includes(row.status)],
      ['待验收', row => row.status === 'review'],
      ['历史', row => ['planned','done','failed','cancelled','interrupted'].includes(row.status)],
    ];
    const focused = queue.contains(document.activeElement) ? document.activeElement.dataset.task : null;
    queue.replaceChildren(element('h2', '', '任务队列'));
    for (const [title, filter] of groups) {
      const rows = board.tasks.filter(filter);
      if (!rows.length) continue;
      const section = element('section', 'evolution-group');
      const heading = element('h3', '', title);
      heading.append(element('span', '', String(rows.length)));
      section.append(heading);
      const list = element('ul', 'evolution-rows');
      const order = rows.map(item => item.id);
      for (const task of rows) {
        const line = element('li', 'evolution-row');
        const open = button('', () => selectTask(task.id), 'evolution-queue-entry');
        open.dataset.task = task.id;
        open.setAttribute('aria-current', task.id === selected ? 'true' : 'false');
        if (task.status === 'queued') open.prepend(element('span', 'evolution-grip', '⠿'));
        const content = element('div');
        content.append(element('strong', '', task.title));
        const source = task.source === 'user' ? '你创建' : 'KKBot 创建';
        const summary = task.status === 'running' ? task.message : [
          task.direction ? board.tasks.find(row => row.id === task.direction)?.title : source, task.version_count ? task.version_count + ' 个版本' : '',
          ['suggested','waiting','failed','interrupted'].includes(task.status) ? statusNames[task.status] : '',
          task.parent_task && task.status === 'queued' &&
            board.tasks.find(row => row.id === task.parent_task)?.status !== 'done' ? '等待前置任务' : '',
        ].filter(Boolean).join(' · ');
        content.append(element('small', '', summary));
        open.append(content);
        line.append(open);
        if (task.status === 'queued') {
          open.draggable = !board.preview;
          open.ondragstart = event => {
            dragging = task.id;
            event.dataTransfer.effectAllowed = 'move';
            event.dataTransfer.setData('text/plain', task.id);
          };
          open.ondragend = () => { dragging = null; };
          line.ondragover = event => {
            if (dragging && dragging !== task.id) event.preventDefault();
          };
          line.ondrop = event => {
            event.preventDefault();
            if (dragging && order.includes(dragging)) move(order, dragging, order.indexOf(task.id));
            dragging = null;
          };
          open.onkeydown = event => {
            if (event.altKey && ['ArrowDown','ArrowUp'].includes(event.key)) {
              event.preventDefault();
              move(order, task.id, order.indexOf(task.id) + (event.key === 'ArrowDown' ? 1 : -1));
            }
          };
          open.title = '拖动排序，或按 Alt + 上下方向键';
        }
        list.append(line);
      }
      section.append(list);
      queue.append(section);
    }
    if (!board.tasks.length) queue.append(element('p', 'evolution-empty', '队列为空。添加任务后，KKBot 可以在后台执行。'));
    if (focused) queue.querySelector('[data-task="' + CSS.escape(focused) + '"]')?.focus({preventScroll: true});
  }

  function move(order, id, index) {
    if (index < 0 || index >= order.length || order.indexOf(id) === index) return;
    const next = order.filter(key => key !== id);
    next.splice(index, 0, id);
    const ids = board.tasks.filter(row => row.status === 'queued').map(row => order.includes(row.id) ? next.shift() : row.id);
    act(() => request('/order', 'PUT', {ids}));
  }

  function selectTask(id, number = null) {
    selected = id;
    version = number;
    tab = null;
    attemptId = null;
    record = null;
    compactDetail = true;
    nav.open('evolution', '/' + id + (number ? '/' + number : ''));
    render(true);
    refresh();
  }

  function getAttempt() {
    const preferred = tab === 'versions' ? record.versions.find(item => item.number === version)?.attempt_id : attemptId;
    return preferred ? record.attempts.find(item => item.id === preferred) : (tab === 'versions' ? null : record.attempts[0]);
  }

  function renderDetail() {
    const scroll = detail.querySelector('.evolution-content')?.scrollTop || 0;
    const expanded = [...detail.querySelectorAll('details[open][data-event]')].map(item => item.dataset.event);
    detail.replaceChildren();
    if (!record) {
      detail.append(element('p', 'evolution-empty', selected ? '正在读取任务详情…' : '选中一个任务查看详情。'));
      return;
    }
    const task = record.task;
    detail.append(button('返回队列', () => {
      compactDetail = false;
      render(true);
    }, 'evolution-back', 'arrow-left'));
    const heading = element('header', 'evolution-task-heading');
    const headingLine = element('div');
    headingLine.append(element('h2', '', task.title), badge(task.status));
    heading.append(headingLine, element('p', '', task.branch ? '目标分支 ' + task.branch : '常规任务'));
    detail.append(heading);
    const bar = element('div', 'evolution-tabs');
    bar.setAttribute('role', 'tablist');
    bar.setAttribute('aria-label', '任务详情');
    tab ||= record.versions.length && ['review','done'].includes(task.status) ? 'versions' : 'overview';
    for (const [key, label] of tabs) {
      const tabButton = button(label, () => {
        tab = key;
        render(true);
        refresh();
      });
      tabButton.setAttribute('role', 'tab');
      tabButton.setAttribute('aria-selected', String(key === tab));
      bar.append(tabButton);
    }
    const content = element('div', 'evolution-content');
    content.setAttribute('role', 'tabpanel');
    content.setAttribute('aria-label', tabs.find(([key]) => key === tab)[1]);
    const foot = element('footer', 'evolution-footer');
    detail.append(bar, content, foot);
    if (record.pending) renderPending(content, record.pending);
    if (tab === 'overview') renderOverview(content, foot, task);
    else if (tab === 'versions') renderVersions(content, foot);
    else if (tab === 'trace') renderTrace(content, expanded);
    else renderArtifacts(content);
    foot.hidden = !foot.childElementCount;
    content.scrollTop = scroll;
  }

  function taskAction(name, payload = {}) {
    return act(() => request('/' + selected + '/' + name, 'POST', payload));
  }

  function actionButton(label, action, style = '') {
    const control = button(label, action, style);
    control.disabled = !!busy || board.preview;
    return control;
  }

  function renderGoals(content, foot, task) {
    const available = record.goals.filter(goal => !goal.batch);
    const submit = actionButton('所选目标加入队列', () =>
      taskAction('select_goals', {ids: available.filter(goal => picked.has(goal.id)).map(goal => goal.id)}), 'evolution-primary');
    function sync() {
      submit.disabled = !!busy || board.preview || !available.some(goal => picked.has(goal.id));
    }
    if (available.length) {
      content.append(button('全选待优化目标', () => {
        available.forEach(goal => picked.add(goal.id));
        render(true);
      }, 'evolution-text-button'));
      foot.append(submit);
    }
    for (const goal of record.goals) {
      const row = element('section', 'evolution-goal');
      if (goal.batch) {
        row.append(goal.batch === task.id ? element('strong', '', goal.title) :
          button(goal.title + ' · 查看执行', () => selectTask(goal.batch), 'evolution-text-button'));
      } else {
        const label = element('label');
        const box = element('input');
        box.type = 'checkbox';
        box.checked = picked.has(goal.id);
        box.disabled = board.preview || !!busy;
        box.onchange = () => {
          if (box.checked) picked.add(goal.id); else picked.delete(goal.id);
          sync();
        };
        label.append(box, goal.title);
        row.append(label);
      }
      row.append(element('p', '', goal.description), element('small', '', '验收 · ' + goal.criteria));
      content.append(row);
    }
    sync();
  }

  function renderStages(content, stages) {
    for (const stage of stages) {
      content.append(element('h3', '', stage.name + ' · ' + (statusNames[stage.status] || stage.status)));
      if (stage.content) content.append(element('p', 'evolution-prose', stage.content));
      if (stage.screenshot) content.append(link('浏览器实测截图', stage.screenshot, true));
    }
  }

  function renderOverview(content, foot, task) {
    if (task.direction) {
      content.append(button('返回优化方向', () => selectTask(task.direction), 'evolution-text-button'));
      renderStages(content, record.stages.filter(stage => stage.attempt === record.attempts[0]?.id));
    }
    if (record.goals.length) {
      content.append(element('h3', '', task.direction ? '本批次目标' : '具体优化目标'));
      renderGoals(content, foot, task);
    }
    content.append(element('h3', '', '任务说明'), element('p', 'evolution-prose', task.prompt),
      element('h3', '', '验收标准'), element('p', 'evolution-prose', task.criteria || '随目标拆解生成'));
    if (task.message) content.append(element('h3', '', '最新进展'), element('p', 'evolution-prose', task.message));
    const actions = {
      queued: [['运行一次','run'],['移出队列','remove']],
      suggested: [['加入队列','admit'],['忽略建议','remove']],
      running: [['停止当前任务','stop']], waiting: [['停止当前任务','stop']],
      failed: [['重新排队','retry']], cancelled: [['重新排队','retry']], interrupted: [['重新排队','retry']],
    };
    for (const [label, operation] of actions[task.status] || []) {
      foot.append(actionButton(label, () => taskAction(operation)));
    }
  }

  function renderPending(content, pending) {
    const card = element('section', 'evolution-pending');
    const holder = element('div', 'evolution-controls');
    if (pending.type === 'approval_request') {
      card.append(element('h3', '', '需要你授权'), element('p', '', pending.justification),
        element('pre', 'evolution-pre', pending.command));
      for (const [label, approved] of [['拒绝', false], ['允许本次', true]]) {
        holder.append(actionButton(label, () => taskAction('approve', {request_id: pending.request_id, approved})));
      }
    } else {
      card.append(element('h3', '', '需要你补充'), element('p', '', pending.question));
      holder.append(actionButton('回答', () => {
        const control = pending.question_type === 'text' ? textField('textarea', 4000) :
          choices(pending.options.map(option => [option,option]));
        control.required = true;
        if (pending.question_type === 'multiple_choice') control.multiple = true;
        modal('回答任务问题', [labeled(pending.question, control)], '提交回答', () =>
          taskAction('answer', {request_id: pending.request_id, answer: control.multiple ?
            [...control.selectedOptions].map(option => option.value) : control.value}));
      }));
    }
    card.append(holder);
    content.append(card);
  }

  function versionAction(action, payload = {}) {
    const id = selected, number = version;
    return act(async () => {
      if (action === 'preview') notice.textContent = '正在部署 V' + number + '…';
      const result = await request('/' + id + '/versions/' + number + '/' + action, 'POST', payload);
      if (result.review && id === selected) selectVersion(result.review);
      if (result.url) notice.textContent = result.browser_opened ? '已在本地浏览器打开 V' + number : '试用服务已就绪，可打开下方的试用链接。';
      if (result.commit) notice.textContent = 'Git 提交 ' + result.commit.slice(0, 7);
    });
  }

  function selectVersion(number) {
    version = number;
    nav.open('evolution', '/' + selected + '/' + number);
    render(true);
    refresh();
  }

  function renderVersions(content, foot) {
    const all = record.versions;
    const selectedVersion = all.find(item => item.number === version) || all[0];
    if (!selectedVersion) {
      content.append(element('p', 'evolution-empty', '完成代码修改后，候选版本会出现在这里。'));
      return;
    }
    version = selectedVersion.number;
    const group = element('div', 'evolution-version-list');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', '候选版本');
    for (const item of all) {
      const row = button('', () => selectVersion(item.number), 'evolution-version');
      row.setAttribute('aria-pressed', String(item.number === version));
      const text = item.summary.split('\n').find(line => line.trim()) || record.task.title;
      row.append(element('strong', '', 'V' + item.number), element('span', 'evolution-version-text', text),
        element('code', '', item.commit.slice(0, 7)), badge(item.status));
      group.append(row);
    }
    content.append(group, element('h3', '', 'V' + version + ' · 版本详情'),
      element('p', 'evolution-meta', '提交于 ' + date.format(new Date(selectedVersion.created_at)) +
        (selectedVersion.parent ? ' · 基于 V' + selectedVersion.parent : '')),
      element('p', 'evolution-prose', selectedVersion.summary));
    renderStages(content, record.stages.filter(stage => stage.attempt === selectedVersion.attempt_id && ['代码测试','浏览器实测'].includes(stage.name)));
    const checks = (events.get(selectedVersion.attempt_id) || []).filter(event => event.type === 'code_command_evidence' ||
      (event.type === 'tool_result' && event.tool === 'evolution_validate'));
    if (checks.length) {
      const list = element('ul', 'evolution-checks');
      for (const check of checks.slice(-6)) {
        const row = element('li');
        const result = check.type === 'tool_result' ? (check.content?.ok ? '通过' : '未通过') :
          check.exit_code === 0 ? '通过' : check.exit_code == null ? '已记录' : '退出码 ' + check.exit_code;
        row.append(element('span', 'evolution-check-result', result), element('code', '',
          check.command || '独立实例验证'));
        if (check.tool === 'evolution_validate' && check.content?.screenshot?.startsWith(API + '/')) {
          row.append(link('截图', check.content.screenshot, true));
        }
        list.append(row);
      }
      content.append(list);
    }
    content.append(button('查看代码改动', async () => {
      const path = '/' + selected + '/versions/' + version + '/diff';
      try {
        const data = await request(path);
        modal('代码改动', [element('pre', 'evolution-pre', data.diff || '无改动')]);
      } catch (error) { notice.textContent = error.message; }
    }, 'evolution-text-button'));
    if (selectedVersion.accepted) content.append(element('p', 'evolution-meta', '正式提交 ' + selectedVersion.accepted));
    if (selectedVersion.reverted) content.append(element('p', 'evolution-meta', '回退提交 ' + selectedVersion.reverted));
    const card = element('div', 'evolution-preview');
    const glyph = element('span', 'evolution-preview-icon');
    glyph.innerHTML = icon('maximize');
    const text = element('div', 'evolution-preview-description');
    text.append(element('strong', '', '试用 KKBot'),
      element('p', '', '在独立实例中体验 V' + version));
    if (selectedVersion.preview) text.append(link('打开试用链接', selectedVersion.preview, true),
      button('关闭试用', () => versionAction('close_preview'), 'evolution-text-button'));
    card.append(glyph, text, actionButton(busy ? '正在处理…' : '试用此版本', () => versionAction('preview'), 'evolution-primary'));
    content.append(card);
    const taskReady = !['queued','running','waiting','done'].includes(record.task.status);
    if (taskReady && selectedVersion.status === 'review') {
      foot.append(element('strong', '', '验收 V' + version),
        actionButton('撤销', () => modal('撤销 V' + version, [element('p', '', '候选将退出验收，快照仍可查看。')], '撤销版本', () => versionAction('reject'))),
        actionButton('重改', () => {
          const feedback = textField('textarea', 8000);
          feedback.required = true;
          modal('从 V' + version + ' 重改', [labeled('还需要修改什么', feedback)], '重新排队', () => versionAction('rework', {feedback: feedback.value}));
        }),
        actionButton('保留并提交', () => versionAction('accept')));
    }
    if (selectedVersion.status === 'accepted') {
      foot.append(actionButton('回退已提交版本', () => modal('回退 V' + version,
        [element('p', '', '将创建一笔 Git 回退提交。')], '回退版本', () => versionAction('revert'))));
    }
  }

  function renderTrace(content, expanded) {
    if (!record.attempts.length) {
      content.append(element('p', 'evolution-empty', '任务开始后将显示执行轨迹。'));
      return;
    }
    const attempt = getAttempt();
    const choose = choices(record.attempts.map((row, index) => [row.id, '执行 ' + (record.attempts.length - index) + ' · ' +
      date.format(new Date(row.created_at))]));
    choose.value = attempt.id;
    choose.onchange = () => {
      attemptId = choose.value;
      render(true);
      refresh();
    };
    content.append(labeled('执行记录', choose));
    for (const event of events.get(attempt.id) || []) {
      if (!actionNames[event.type] && !(event.node && !event.parent && event.status === 'running')) continue;
      const row = eventLine(event);
      row.dataset.event = String(event.event_seq);
      row.open = expanded.includes(row.dataset.event);
      content.append(row);
    }
  }

  function renderArtifacts(content) {
    for (const [index, run] of record.attempts.entries()) {
      const stages = record.stages.filter(stage => stage.attempt === run.id);
      if (stages.length) {
        content.append(element('h3', '', '执行 ' + (record.attempts.length - index)));
        renderStages(content, stages);
      }
    }
    const attempt = getAttempt();
    const list = events.get(attempt?.id) || [];
    const output = list.findLast(event => event.type === 'response');
    const files = list.findLast(event => event.type === 'workspace_files')?.files || [];
    const screenshots = list.filter(event => event.type === 'tool_result' && event.tool === 'evolution_validate' &&
      event.content?.screenshot?.startsWith(API + '/'));
    if (output) content.append(element('h3', '', '任务输出'), element('p', 'evolution-prose', output.content));
    for (const file of files) {
      if (file.change === 'deleted') continue;
      const url = '/api/sessions/' + encodeURIComponent(attempt.session_id) + '/runs/' +
        encodeURIComponent(attempt.id) + '/file?path=' + encodeURIComponent(file.path);
      const row = element('div', 'evolution-artifact');
      row.append(link(file.path, url), link('预览', url + '&preview=1', true));
      content.append(row);
    }
    for (const [index, event] of screenshots.entries()) {
      const row = element('div', 'evolution-artifact');
      row.append(link('验证截图 ' + (index + 1), event.content.screenshot, true));
      content.append(row);
    }
    if (!record.stages.length && !output && !files.length && !screenshots.length) content.append(element('p', 'evolution-empty', '暂无任务产物。'));
  }

  function modal(title, body, label, submit) {
    const form = element('form');
    const localError = element('p', 'evolution-notice');
    localError.setAttribute('role', 'alert');
    const actions = element('footer', 'evolution-controls');
    actions.append(button(submit ? '取消' : '关闭', () => dialog.close()));
    if (submit) {
      const primary = element('button', 'evolution-button evolution-primary', label);
      primary.type = 'submit';
      actions.append(primary);
      form.onsubmit = async event => {
        event.preventDefault();
        primary.disabled = true;
        try {
          if (await submit() !== false) dialog.close();
          else localError.textContent = notice.textContent;
        } catch (error) { localError.textContent = error.message; }
        finally { primary.disabled = false; }
      };
    }
    form.append(element('h2', '', title), ...body, localError, actions);
    dialog.replaceChildren(form);
    dialog.setAttribute('aria-label', title);
    dialog.showModal();
  }

  function newTask(draft = {}) {
    const title = textField('input', 180);
    const prompt = textField('textarea', 16000);
    const criteria = textField('textarea', 8000);
    title.required = prompt.required = criteria.required = true;
    const kind = choices([['code','改进 KKBot 代码'],['general','常规任务']]);
    title.value = (draft.title || '').slice(0, 180);
    prompt.value = (draft.prompt || '').slice(0, 16000);
    if (draft.title || draft.prompt) kind.value = 'general';
    const directory = choices([['', '当前 KKBot 源码'], ...board.projects.map(project => [project.path, project.name])]);
    const branch = textField('input', 240);
    branch.placeholder = board.target?.branch || '使用仓库当前分支';
    const mode = choices([['safe', '安全模式'], ['ask', '工具执行前询问']]);
    const branchField = labeled('目标分支', branch);
    const modeField = labeled('执行模式', mode);
    const codeMode = element('p', 'evolution-prose', '先分析方向，由你勾选具体目标后，再进入设计、开发和测试。');
    const directoryField = labeled('工作目录', directory);
    const sync = () => {
      const code = kind.value === 'code';
      criteria.required = !code;
      criteria.placeholder = code ? '选填，可在分析后查看每项目标的验收条件' : '';
      branchField.hidden = codeMode.hidden = !code;
      modeField.hidden = code;
      directory.options[0].textContent = code ? '当前 KKBot 源码' : '默认工作空间';
    };
    kind.onchange = sync;
    sync();
    modal('新建任务', [labeled('任务类型', kind), labeled('任务名称', title), labeled('任务说明', prompt),
      labeled('验收标准', criteria), directoryField, branchField, modeField, codeMode], '加入队列', () => act(async () => {
      const task = await request('', 'POST', {title: title.value, prompt: prompt.value, criteria: criteria.value,
        kind: kind.value, directory: directory.value, branch: branch.value, execution_mode: kind.value === 'code' ? 'auto' : mode.value});
      selectTask(task.id);
    }));
  }

  async function act(handler) {
    if (busy) return false;
    busy = true;
    notice.textContent = '';
    render();
    try {
      await handler();
      return true;
    } catch (error) {
      notice.textContent = error.message;
      return false;
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function refresh() {
    if (!visible) return;
    const index = ++requestIndex;
    try {
      const fresh = await request();
      if (index !== requestIndex || !visible) return;
      if (!fresh.goal_selection) {
        board = null;
        auto.disabled = pause.disabled = add.disabled = true;
        queue.replaceChildren();
        detail.replaceChildren();
        notice.textContent = '重启 KKBot 主服务后即可使用目标队列。';
        return;
      }
      if (!board) notice.textContent = '';
      board = fresh;
      nav.badge('evolution', fresh.attention);
      if (location.hash === '#evolution/new' && !dialog.open && !fresh.preview) {
        const raw = sessionStorage.getItem('kkbot:evolution:draft');
        if (raw) {
          sessionStorage.removeItem('kkbot:evolution:draft');
          newTask(JSON.parse(raw));
        }
      }
      if (!selected) selected = fresh.tasks.find(row => row.status === 'running')?.id ||
        fresh.tasks.find(row => row.status === 'review')?.id || fresh.tasks[0]?.id;
      const loaded = selected ? await request('/' + selected) : null;
      if (index !== requestIndex || !visible) return;
      record = loaded;
      if (record && !version) version = record.versions[0]?.number;
      render();
      const chosen = record && getAttempt();
      if (tab !== 'overview' && chosen) {
        const existing = events.get(chosen.id) || [];
        const after = existing.at(-1)?.event_seq || 0;
        const {events: batch} = await request('/' + selected + '/attempts/' + chosen.id + '?after=' + after);
        if (index !== requestIndex || !visible) return;
        if (batch.length) events.set(chosen.id, existing.concat(batch));
        render();
      }
    } catch (error) {
      if (index === requestIndex && visible) notice.textContent = error.message;
    }
  }

  async function updateIndicator() {
    if (visible) return;
    try {
      const data = await request('/indicator');
      nav.badge('evolution', data.attention);
      if (data.preview && !document.querySelector('.evolution-trial-label')) {
        const response = await fetch('/api/evolution-preview');
        if (!response.ok) return;
        const {label} = await response.json();
        document.title = 'KKBot 试用 · ' + label;
        document.querySelector('.rail-footer').prepend(element('span', 'evolution-trial-label', '试用 ' + label.split(' · ')[0]));
      }
    } catch { /* Keep navigation usable while the backend is reconnecting. */ }
  }

  function routeChanged() {
    if (!visible) return;
    const [id, number] = locationSelection();
    if (id && (id !== selected || number !== version)) {
      if (id !== selected) {
        record = null;
        tab = null;
        attemptId = null;
      }
      selected = id;
      version = number;
      compactDetail = true;
      refresh();
    }
  }
  const stylesheet = element('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = '/plugins/evolution/style.css';
  document.head.append(stylesheet);
  ctx.onDispose(() => stylesheet.remove());
  ctx.onDispose(nav.register({id: 'evolution', label: '自我进化', icon: 'refresh-cw', order: 25, panel,
    enter() {
      visible = true;
      routeChanged();
      refresh();
      timer = setInterval(refresh, 1500);
    },
    leave() {
      visible = false;
      clearInterval(timer);
      if (dialog.open) dialog.close();
    },
  }));
  window.addEventListener('hashchange', routeChanged);
  updateIndicator();
  indicators = setInterval(updateIndicator, 7000);
  ctx.onDispose(() => {
    window.removeEventListener('hashchange', routeChanged);
    clearInterval(timer);
    clearInterval(indicators);
  });
}
