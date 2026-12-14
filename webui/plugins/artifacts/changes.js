import {element, icon} from '../workbench/dom.js';

const labels = {added: '新增', modified: '修改', deleted: '删除'};
const kinds = {'+': 'added', '-': 'deleted', '@': 'hunk', '\\': 'note'};
const diffReasons = {
  baseline_budget: '本轮任务开始时，工作区快照达到预算，未保存此文件的原始内容。',
  file_size: '文件超过 64 KiB，无法生成文本差异。',
  file_lines: '文件超过 1,500 行，无法生成文本差异。',
  format: '文件为二进制或非 UTF-8 编码，无法生成文本差异。',
  read: '生成快照时文件已发生变化或无法读取。',
  output_budget: '本轮任务的差异总量已达到预览上限。',
};

export function changeRuns(session) {
  return (session?.runs || []).flatMap(run => {
    const event = run.events?.findLast(item => item.type === 'workspace_files' && item.diffs);
    return event && (event.files.length || event.incomplete) ? [{run, event}] : [];
  }).reverse();
}

function fileDiff(file, expanded) {
  const details = element('details', 'change-file');
  const summary = element('summary', 'workbench-file-row');
  summary.innerHTML = icon('chevron-right');
  const path = element('span', 'change-path', file.path);
  path.title = file.path;
  summary.append(path, element('span', 'change-badge '+file.change, labels[file.change]));
  details.append(summary);

  function renderPatch() {
    if (!details.open || details.childElementCount > 1) return;
    if (file.diff?.length) {
      const pre = element('pre', 'change-patch');
      pre.tabIndex = 0;
      pre.setAttribute('aria-label', file.path+' 的逐行改动');
      const code = element('code');
      for (const line of file.diff) {
        const kind = kinds[line[0]] || 'context';
        code.append(element('span', 'change-line '+kind, line+'\n'));
      }
      pre.append(code);
      details.append(pre);
    }
    const notes = {
      truncated: '差异超出预览上限，仅显示前面的改动。',
      unavailable: diffReasons[file.diff_reason] || '此次历史记录未保存文本差异。',
      unchanged: '文件元数据发生变化，文本内容一致。',
    };
    if (notes[file.diff_status]) details.append(element('p', 'change-note', notes[file.diff_status]));
  }

  details.open = expanded;
  details.ontoggle = renderPatch;
  renderPatch();
  return details;
}

export function changesPane() {
  const pane = element('section', 'workbench-pane workbench-changes');
  const bar = element('div', 'workbench-bar');
  const heading = element('span', 'workbench-path');
  const select = element('select', 'change-run-select');
  select.setAttribute('aria-label', '查看某轮任务的改动');
  const list = element('div', 'change-files');
  bar.append(heading, select);
  pane.append(bar, list);
  let sessionId, runs = [], selected;

  function show(id) {
    const entry = runs.find(item => item.run.id === id) || runs[0];
    selected = entry?.run.id;
    list.replaceChildren();
    heading.textContent = entry ? `${entry.event.files.length} 个文件改动` : '文件改动';
    heading.title = entry?.event.workdir || entry?.run.workdir || '';
    if (!entry) {
      list.append(element('p', 'change-note', '本会话暂无文件改动记录。'));
      return;
    }
    select.value = selected;
    if (entry.event.incomplete) list.append(element('p', 'change-note', '工作目录扫描未完成，记录可能不完整。'));
    const first = entry.event.files.find(file => file.diff?.length) || entry.event.files[0];
    for (const file of entry.event.files) list.append(fileDiff(file, file === first));
    list.scrollTop = 0;
  }

  select.onchange = () => show(select.value);
  return {pane, update(session, revealRunId, entries = changeRuns(session)) {
    if (sessionId !== session?.id) selected = undefined;
    sessionId = session?.id;
    runs = entries;
    select.replaceChildren(...runs.map(({run}, index) => {
      const title = run.prompt?.trim().replace(/\s+/g, ' ').slice(0, 48);
      const option = element('option', '', title || '第 '+(runs.length-index)+' 轮改动');
      option.value = run.id;
      return option;
    }));
    select.hidden = runs.length < 2;
    show(revealRunId || selected);
  }};
}
