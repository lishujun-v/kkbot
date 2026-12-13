import {button, element, icon} from './ui.js';

export function createControls(runOptions, signal, changeSettings) {
  const controls = element('div', 'creation-agent-controls');
  const drafts = element('div', 'creation-attachments');
  const files = element('input');
  files.type = 'file';
  files.multiple = files.hidden = true;
  const attachments = [];

  function action(label, glyph) {
    const control = button('', 'creation-icon', glyph);
    control.setAttribute('aria-label', label);
    control.dataset.tip = label;
    controls.append(control);
    return control;
  }

  const attach = action('添加附件', 'paperclip');
  attach.onclick = () => files.click();
  files.onchange = () => {
    for (const file of files.files) {
      const item = {file};
      attachments.push(item);
      const remove = button(file.name, 'rail-page-action', 'x');
      remove.setAttribute('aria-label', '移除附件 ' + file.name);
      remove.onclick = () => {
        attachments.splice(attachments.indexOf(item), 1);
        remove.remove();
      };
      drafts.append(remove);
    }
    files.value = '';
  };

  function picker(label, glyph, sourceId) {
    const source = document.getElementById(sourceId);
    const wrapper = element('label', 'creation-icon');
    const select = element('select');
    select.setAttribute('aria-label', label);
    let desired;
    function refresh() {
      wrapper.dataset.tip = label + ' · ' + (select.selectedOptions[0]?.text || '未选择');
    }
    function load() {
      const selected = desired ?? select.value;
      select.replaceChildren(...Array.from(source.options, option => option.cloneNode(true)));
      select.value = Array.from(source.options).some(option => option.value === selected) ? selected : source.value;
      refresh();
    }
    load();
    const observer = new MutationObserver(load);
    observer.observe(source, {childList: true});
    signal.addEventListener('abort', () => observer.disconnect(), {once: true});
    select.onchange = () => { desired = select.value; refresh(); };
    wrapper.append(icon(glyph), select);
    controls.append(wrapper);
    return {
      select,
      sync(value) {
        desired = value;
        load();
      },
    };
  }

  const task = picker('工作模式', 'sliders', 'task-mode');
  const execution = picker('工具授权', 'shield-check', 'execution-mode');
  const model = picker('模型', 'cpu', 'model-select');
  const pickers = {task_mode: task, execution_mode: execution, model_id: model};
  for (const [key, picker] of Object.entries(pickers)) {
    picker.select.addEventListener('change', () => {
      const changes = {[key]: picker.select.value};
      if (key === 'model_id') changes.reasoning_effort = effort() ?? null;
      changeSettings(changes);
    });
  }
  function effort() {
    const defaults = runOptions();
    return defaults.model_id === model.select.value ? defaults.reasoning_effort : undefined;
  }
  const stop = action('停止', 'square');
  const send = action('发送', 'arrow-up');
  send.type = 'submit';
  stop.classList.add('creation-primary');
  send.classList.add('creation-primary');

  async function compose(message) {
    const options = {
      task_mode: task.select.value, execution_mode: execution.select.value, model_id: model.select.value || null,
      reasoning_effort: effort(),
    };
    const paths = [];
    for (const item of attachments) {
      if (!item.path) {
        const data = new FormData();
        data.append('file', item.file);
        const response = await fetch('/api/attachments', {method: 'POST', body: data, signal});
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || '附件上传失败');
        item.path = result.path;
      }
      paths.push('- ' + item.path);
    }
    const question = (message || '请处理这些附件。') + (paths.length ? '\n\n附件文件路径：\n' + paths.join('\n') : '');
    return {question, options};
  }

  return {
    controls, files, drafts, send, stop, attachments, compose,
    sync(settings) {
      for (const [key, picker] of Object.entries(pickers)) {
        if (settings[key] && picker.select.value !== settings[key]) picker.sync(settings[key]);
      }
    },
    clear() {
      drafts.replaceChildren();
      attachments.length = 0;
    },
  };
}
