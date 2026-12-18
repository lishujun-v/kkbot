import {button, element, request} from './ui.js';

export function parseSuggestion(text, template) {
  const match = text?.match(/^```kkbot-edit\s*\n([\s\S]*?)\n```\s*$/m);
  if (!match) return;
  try {
    const {revision, sections} = JSON.parse(match[1]);
    if (!Number.isInteger(revision) || !sections || Array.isArray(sections)) return;
    const changes = Object.entries(sections).map(([name, after]) => ({
      section: template.sections.indexOf(name), after,
    }));
    if (!changes.length || changes.some(change => change.section < 0 ||
      typeof change.after !== 'string' || change.after.length > 16000)) return;
    return {revision, changes, summary: text.replace(match[0], '').trim()};
  } catch {
    return;
  }
}

export function createChanges(project, template, areas, save, dirty, show) {
  const panel = element('div', 'creation-changes');
  let generation = 0;

  function comparison(changes) {
    const block = element('div', 'creation-comparison');
    for (const {section, before, after} of changes) {
      block.append(element('strong', '', template.sections[section]),
        element('small', '', '原文'), element('p', '', before || '（空）'),
        element('small', '', '修改后'), element('p', 'creation-after', after || '（空）'));
    }
    return block;
  }

  async function history() {
    const token = ++generation;
    panel.textContent = '正在读取…';
    try {
      await save();
      const records = await request('/' + project.id + '?history=notes');
      if (token !== generation) return;
      panel.textContent = records.length ? '' : '暂无笔记修改记录';
      for (const record of records) {
        const item = element('details');
        item.append(element('summary', '', new Date(record.updated).toLocaleString() + ' · ' +
          record.changes.map(change => template.sections[change.section]).join('、')), comparison(record.changes));
        panel.append(item);
      }
    } catch (error) {
      if (token === generation) panel.textContent = error.message;
    }
  }

  function card({revision, changes}) {
    const box = element('div', 'creation-change');
    const preview = button('查看改动');
    const apply = button('应用到项目', 'rail-page-action creation-primary');
    const status = element('p');
    box.append(element('strong', '', '修改建议'), element('p', '',
      changes.map(change => template.sections[change.section]).join('、')), preview, apply, status);
    function valid() {
      if (!dirty() && project.revision === revision) return true;
      status.textContent = '项目已更新，请根据最新内容重新生成建议。';
      return false;
    }
    preview.onclick = () => {
      if (!valid()) return;
      generation++;
      panel.replaceChildren(comparison(changes.map(change => ({...change, before: project.notes[change.section]}))));
      const confirm = button('应用到项目', 'rail-page-action creation-primary creation-preview-apply');
      const message = element('p');
      confirm.onclick = () => {
        if (valid()) apply.click();
        else message.textContent = status.textContent;
      };
      panel.append(confirm, message);
      show('changes');
    };
    apply.onclick = async () => {
      if (!valid()) return;
      apply.disabled = true;
      for (const {section, after} of changes) {
        areas[section].value = after;
        areas[section].dispatchEvent(new Event('input'));
      }
      show('notes');
      try {
        await save();
        status.textContent = '已应用到项目';
        preview.hidden = apply.hidden = true;
      } catch (error) {
        status.textContent = error.message;
      }
    };
    return box;
  }
  return {panel, history, card};
}
