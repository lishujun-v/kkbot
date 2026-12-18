export const statusLabels = {running: '讨论中', completed: '已结束', failed: '待重试', interrupted: '已中断'};
export const icon = name => `<svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#${name}"></use></svg>`;

const levels = ['达成共识', '较低', '中等', '较高'];
const stances = {agree: '赞同', qualify: '有保留', disagree: '有分歧'};

export function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content != null) node.textContent = content;
  return node;
}

function disclosure(className, label) {
  const details = element('details', className);
  details.append(element('summary', '', label));
  return details;
}

function button(className) {
  const node = element('button', className);
  node.type = 'button';
  node.setAttribute('aria-controls', 'discussion-inspector');
  return node;
}

function stageLabel(state) {
  if (state.stage === 'judging') return '法官裁决中';
  if (state.speaking.length) return state.speaking.join('、') + ' 正在发言';
  if (state.status === 'completed') return state.stop_reason === 'consensus' ? '已达成共识' : '已完成讨论';
  return statusLabels[state.status];
}

function setupDetails(state) {
  const details = disclosure('discussion-setup', '讨论详情');
  const content = element('div', 'discussion-setup-content');
  content.append(element('h2', '', '目标'), element('p', 'discussion-goal', state.goal));
  content.append(element('p', 'discussion-meta',
    `${state.participants.length} 位参与者 · 同时最多 ${state.concurrency} 人发言 · ${state.model_name}`));
  if (state.materials.length) {
    content.append(element('h2', '', '参考物料'));
    const list = element('ul');
    for (const material of state.materials) list.append(element('li', '', material.path + (material.truncated ? '（已截取）' : '')));
    content.append(list);
  }
  details.append(content);
  return details;
}

function showDivergence(container, state) {
  const byRound = new Map((state.divergence_history || []).map(item => [item.round, item.level]));
  if (state.verdict?.consensus) byRound.set(state.verdict.round, 0);
  const round = state.verdict?.round;
  const latest = byRound.get(round);
  const previous = byRound.get(round - 1);
  const status = levels[latest] ?? (round ? '暂无评级' : '待首轮裁决');
  const trend = Number.isInteger(latest) && Number.isInteger(previous)
    ? (latest < previous ? '较上轮收敛' : latest > previous ? '较上轮扩大' : '与上轮持平') : '';

  const heading = element('div', 'discussion-divergence-heading');
  heading.append(element('h2', '', '分歧趋势'));
  const label = element('span', 'discussion-divergence-status', status);
  if (Number.isInteger(latest)) label.dataset.level = latest;
  heading.append(label);
  const list = element('ol', 'discussion-rounds');
  for (let number = 1; number <= state.max_rounds; number++) {
    const level = byRound.get(number);
    const description = `第 ${number} 轮：${levels[level] ?? (round >= number ? '暂无评级' : '待裁决')}`;
    const item = element('li', 'discussion-round');
    item.title = description;
    item.setAttribute('aria-label', description);
    if (Number.isInteger(level)) item.dataset.level = level;
    if (number === state.round) item.setAttribute('aria-current', 'step');
    const mark = element('span', 'discussion-round-mark');
    const axis = element('span', 'discussion-round-number', String(number));
    mark.setAttribute('aria-hidden', 'true');
    axis.setAttribute('aria-hidden', 'true');
    item.append(mark, axis);
    list.append(item);
  }
  container.replaceChildren(heading, list);
  if (round) {
    container.append(element('p', 'discussion-trend-caption', `第 ${round} 轮裁决${trend ? ' · ' + trend : ''}`));
  }
}

function showVerdict(container, state, render) {
  const verdict = state.verdict;
  container.append(element('h2', '', '法官裁决'));
  if (!verdict) {
    container.append(element('p', 'discussion-inspector-empty',
      state.stage === 'judging' ? '正在判断本轮是否存在实质分歧…' : '首轮发言结束后，法官将评估分歧。'));
    return;
  }
  if (state.stage === 'judging') container.append(element('p', 'discussion-inspector-note', '正在评估新一轮发言'));
  const outcome = verdict.consensus ? '已达成共识' : state.stop_reason === 'round_limit'
    ? '达到轮次上限，仍有分歧' : `第 ${verdict.round} 轮裁决`;
  container.append(element('p', 'discussion-outcome', outcome));
  const summary = element('div', 'discussion-summary');
  summary.innerHTML = render(verdict.summary);
  summary.querySelectorAll('.copy').forEach(control => {
    control.onclick = () => navigator.clipboard.writeText(control.closest('.code').querySelector('code').textContent);
  });
  container.append(summary);
  if (verdict.differences.length) {
    const issues = element('ul', 'discussion-issues');
    for (const issue of verdict.differences) issues.append(element('li', '', issue));
    container.append(element('h3', '', '未决分歧'), issues);
  }
}

function showParticipant(container, person, state, current, select, roleOpen) {
  const name = person.name;
  container.append(element('h2', '', name));
  const status = state.speaking.includes(name) ? '正在发言' : current ? '第 ' + current.round + ' 轮' : '待发言';
  const role = disclosure('discussion-role', '角色说明');
  role.open = roleOpen;
  role.append(element('p', '', person.description));
  container.append(role);
  if (!current) {
    container.append(element('p', 'discussion-inspector-empty',
      status === '正在发言' ? '正在发言，结论待提交…' : '这位参与者还没有提交结论。'));
    return;
  }
  container.append(element('h3', 'discussion-conclusion-heading', `最新结论 · 第 ${current.round} 轮`));
  if (state.speaking.includes(name)) container.append(element('p', 'discussion-inspector-note', '正在更新结论'));
  container.append(element('p', 'discussion-conclusion', current.text));
  if (!current.peer_views?.length) {
    container.append(element('p', 'discussion-inspector-note', '这次发言暂无对其他参与者的回应。'));
    return;
  }
  container.append(element('h3', '', '对其他人的回应'));
  const list = element('ul', 'discussion-peer-views');
  for (const peer of current.peer_views) {
    if (!Object.hasOwn(stances, peer.stance)) continue;
    const row = element('li', 'discussion-peer-view');
    const target = button('discussion-peer-link');
    target.textContent = peer.name;
    target.onclick = () => select(peer.name);
    const stance = element('span', 'discussion-stance', stances[peer.stance]);
    stance.dataset.stance = peer.stance;
    row.append(target, stance, element('p', '', peer.comment));
    list.append(row);
  }
  container.append(list);
}

export function createRoundtable(initial, render, onResume) {
  const root = element('div', 'discussion-detail');
  const heading = element('header', 'discussion-heading discussion-detail-heading');
  heading.append(element('h1', '', initial.topic), setupDetails(initial));
  const layout = element('div', 'discussion-room');
  const main = element('div', 'discussion-table-column');
  const board = element('section', 'discussion-board');
  const roomHead = element('header', 'discussion-room-heading');
  const live = element('p', 'discussion-stage');
  const rounds = element('span', 'discussion-round-label');
  roomHead.append(element('h2', '', '圆桌讨论'), rounds, live);

  const table = element('div', 'discussion-table');
  table.setAttribute('role', 'group');
  table.setAttribute('aria-label', '圆桌座位');
  const tabletop = element('div', 'discussion-tabletop');
  tabletop.setAttribute('aria-hidden', 'true');
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.classList.add('discussion-relations');
  svg.setAttribute('viewBox', '0 0 100 100');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  table.append(tabletop, svg);
  const judge = button('discussion-seat discussion-judge-seat');
  judge.innerHTML = `<span class="discussion-seat-token">${icon('scale')}</span><span class="discussion-seat-name">法官</span><span class="discussion-seat-status"></span>`;
  judge.onclick = () => select(null);
  table.append(judge);

  const seats = new Map();
  const count = initial.participants.length;
  for (const [index, person] of initial.participants.entries()) {
    const angle = count === 2 ? Math.PI * index : 2 * Math.PI * index / count - Math.PI / 2;
    const x = 50 + 39 * Math.cos(angle);
    const y = 50 + 38 * Math.sin(angle);
    const control = button('discussion-seat discussion-participant-seat');
    control.style.setProperty('--seat-x', x + '%');
    control.style.setProperty('--seat-y', y + '%');
    control.title = person.name;
    const token = element('span', 'discussion-seat-token', Array.from(person.name.trim())[0]);
    token.setAttribute('aria-hidden', 'true');
    const wave = element('span', 'discussion-seat-wave');
    wave.setAttribute('aria-hidden', 'true');
    wave.innerHTML = '<i></i><i></i><i></i>';
    token.append(wave);
    control.append(token, element('span', 'discussion-seat-name', person.name), element('span', 'discussion-seat-status'));
    control.onclick = () => select(person.name);
    table.append(control);
    seats.set(person.name, {control, x, y});
  }

  const divergence = element('section', 'discussion-divergence');
  board.append(roomHead, table);
  main.append(board, divergence);
  const inspector = element('section', 'discussion-inspector');
  inspector.id = 'discussion-inspector';
  inspector.setAttribute('aria-label', '当前查看的结论');
  const alert = element('div', 'discussion-run-error');
  alert.hidden = true;
  const error = element('p');
  const resume = element('button', 'discussion-primary', '继续讨论');
  resume.type = 'button';
  resume.onclick = () => onResume(state.id, resume);
  alert.append(error, resume);
  layout.append(main, inspector);
  root.append(heading, alert, layout);

  let state, selected = null, inspectorKey, trendKey;
  function select(name) {
    if (name !== null && !seats.has(name)) return;
    selected = name;
    updateInspector();
    // Keep keyboard focus in the selected view when a response changes the current seat.
    if (root.clientWidth < 760 || inspector.contains(document.activeElement)) {
      const title = inspector.querySelector('h2');
      title.tabIndex = -1;
      title.focus({preventScroll: true});
      title.scrollIntoView({block: 'nearest'});
    }
  }

  function updateInspector() {
    judge.setAttribute('aria-pressed', selected === null);
    for (const [name, seat] of seats) seat.control.setAttribute('aria-pressed', name === selected);
    const current = selected !== null && Object.hasOwn(state.conclusions, selected) ? state.conclusions[selected] : null;
    const key = JSON.stringify(selected === null
      ? [state.verdict, state.stop_reason, state.stage === 'judging']
      : [selected, current, state.speaking.includes(selected)]);
    if (key === inspectorKey) return;
    inspectorKey = key;
    const roleOpen = inspector.querySelector('h2')?.textContent === selected && inspector.querySelector('.discussion-role')?.open;
    const focusedPeer = inspector.contains(document.activeElement) ? document.activeElement.textContent : null;
    const previousFocus = document.activeElement;
    inspector.replaceChildren();
    svg.replaceChildren();
    if (selected === null) showVerdict(inspector, state, render);
    else {
      showParticipant(inspector, initial.participants.find(person => person.name === selected), state, current, select, roleOpen);
      const source = seats.get(selected);
      for (const peer of current?.peer_views ?? []) {
        const target = seats.get(peer.name);
        if (!target || !Object.hasOwn(stances, peer.stance)) continue;
        const line = document.createElementNS(svg.namespaceURI, 'line');
        for (const [attr, value] of Object.entries({x1: source.x, y1: source.y, x2: target.x, y2: target.y})) {
          line.setAttribute(attr, value);
        }
        line.dataset.stance = peer.stance;
        svg.append(line);
      }
    }
    if (focusedPeer) {
      const equivalent = [...inspector.querySelectorAll('button, summary')].find(node => node.textContent === focusedPeer);
      const target = equivalent ?? inspector.querySelector('h2');
      if (target.tagName === 'H2') target.tabIndex = -1;
      if (!previousFocus.isConnected) target.focus({preventScroll: true});
    }
  }

  function update(next) {
    state = next;
    const label = stageLabel(state);
    if (live.textContent !== label) live.textContent = label;
    live.dataset.running = state.status === 'running';
    rounds.textContent = `第 ${state.round} / ${state.max_rounds} 轮`;
    judge.dataset.active = state.stage === 'judging';
    judge.querySelector('.discussion-seat-status').textContent = state.stage === 'judging' ? '裁决中' : '';
    for (const [name, seat] of seats) {
      const speaking = state.speaking.includes(name);
      seat.control.dataset.active = speaking;
      seat.control.querySelector('.discussion-seat-status').textContent = speaking ? '发言中' : '';
    }
    alert.hidden = !state.error;
    error.textContent = state.error ?? '';
    const key = JSON.stringify([state.round, state.verdict?.round, state.verdict?.consensus, state.divergence_history]);
    if (key !== trendKey) {
      trendKey = key;
      showDivergence(divergence, state);
    }
    updateInspector();
    return `第 ${state.round} 轮，${label}`;
  }

  return {root, update, context() {
    const {id, topic, goal, status, round, verdict, conclusions, participants} = state;
    return {id, topic, goal, status, round, selected: selected ?? '法官',
      current: selected === null ? verdict : conclusions[selected],
      participants: participants.map(person => person.name), verdict, conclusions};
  }};
}
