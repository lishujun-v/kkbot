import {chooseProjectDirectory} from '../chat/project-picker.js';
import {discussions} from './api.js';

const MAX_MATERIALS = 6;

export function openDiscussionForm({projects, modelSelect, onCreate}) {
  const dialog = document.createElement('dialog');
  dialog.className = 'discussion-dialog';
  dialog.setAttribute('aria-labelledby', 'discussion-form-title');
  dialog.innerHTML = `
    <form>
      <header class="discussion-dialog-head">
        <div><h2 id="discussion-form-title">新建讨论</h2><p>确定议题和目标，然后为每位参与者分配一个独立视角。</p></div>
        <button class="discussion-icon-button" type="button" data-close aria-label="关闭"><svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#x"></use></svg></button>
      </header>
      <div class="discussion-form-body">
        <fieldset class="discussion-fields">
          <label>讨论议题<input name="topic" maxlength="240" placeholder="例如：当前项目应优先支持哪种部署方式？" required autofocus></label>
          <label>讨论目标<textarea name="goal" rows="2" maxlength="1000" placeholder="例如：选定首发方案，并说明取舍和未解决的问题" required></textarea></label>
          <label>讨论模型<select name="model"></select></label>
          <section class="discussion-form-section" aria-labelledby="discussion-material-label">
            <h3 id="discussion-material-label">参考物料 <small>可选</small></h3>
            <p>目录提供根目录清单和 README 摘要。文件和附件支持 UTF-8 文本。生成角色和讨论时会向所选模型发送截取后的参考内容。</p>
            <div class="discussion-material-controls">
              <select name="project" aria-label="已添加的项目"><option value="">选择已添加的项目</option></select>
              <button type="button" data-browse>浏览目录</button>
              <button type="button" data-attach>上传附件</button>
              <input name="files" type="file" multiple hidden>
            </div>
            <div class="discussion-material-controls">
              <input name="path" aria-label="文件或目录路径" placeholder="输入文件或目录路径">
              <button type="button" data-add>添加路径</button>
            </div>
            <ul class="discussion-materials" aria-label="已选择的参考物料" hidden></ul>
          </section>
          <section class="discussion-form-section" aria-labelledby="discussion-role-label">
            <div class="discussion-form-section-heading">
              <h3 id="discussion-role-label">讨论规则与角色</h3>
              <button type="button" data-generate>自动生成角色</button>
            </div>
            <div class="discussion-numbers">
              <label>参与人数<input name="count" type="number" min="2" max="8" value="3" required></label>
              <label>最大轮次<input name="rounds" type="number" min="1" max="12" value="4" required></label>
              <label>同时发言上限<input name="concurrency" type="number" min="1" max="3" value="2" required></label>
            </div>
            <p>每轮每位参与者更新一份结论。法官在轮末裁决，无实质分歧时可以提前结束。</p>
            <div class="discussion-role-fields"></div>
          </section>
        </fieldset>
      </div>
      <footer class="discussion-form-footer">
        <p class="discussion-form-status" role="status" aria-live="polite"></p>
        <button type="button" data-cancel>取消</button>
        <button class="discussion-primary" type="submit">开始讨论</button>
      </footer>
    </form>`;
  document.body.append(dialog);

  const form = dialog.querySelector('form');
  const fields = form.elements;
  const roleFields = dialog.querySelector('.discussion-role-fields');
  const materialsList = dialog.querySelector('.discussion-materials');
  const status = dialog.querySelector('.discussion-form-status');
  const fieldset = dialog.querySelector('fieldset');
  const submit = form.querySelector('[type=submit]');
  const cancel = form.querySelector('[data-cancel]');
  const close = form.querySelector('[data-close]');
  const materials = [];
  let draftRoles = [], action = '';
  for (const option of modelSelect.options) fields.model.append(option.cloneNode(true));
  fields.model.value = modelSelect.value;
  projects.list().then(items => {
    for (const item of items) fields.project.add(new Option(item.name, item.path));
  }).catch(() => {}); // Browse and direct paths are still available.

  function currentRoles() {
    return [...roleFields.children].map(row => ({
      name: row.querySelector('input').value, description: row.querySelector('textarea').value,
    }));
  }

  function renderRoles(next = []) {
    const count = fields.count.valueAsNumber;
    if (!Number.isInteger(count) || count < 2 || count > 8) return;
    if (next.length) draftRoles = next;
    fields.concurrency.max = count;
    if (fields.concurrency.valueAsNumber > count) fields.concurrency.value = count;
    roleFields.replaceChildren();
    for (let index = 0; index < count; index++) {
      const row = document.createElement('div');
      row.className = 'discussion-role-field';
      row.innerHTML = `<label>角色 ${index + 1}<input required maxlength="32" placeholder="例如：维护工程师"></label>
        <label>角色描述<textarea required maxlength="480" rows="2" placeholder="这个角色的独立立场和判断标准"></textarea></label>`;
      row.querySelector('input').value = draftRoles[index]?.name ?? '';
      row.querySelector('textarea').value = draftRoles[index]?.description ?? '';
      roleFields.append(row);
    }
  }

  function renderMaterials() {
    materialsList.replaceChildren();
    materialsList.hidden = materials.length === 0;
    materials.forEach((item, index) => {
      const li = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = item.label;
      label.title = item.path || item.label;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'discussion-icon-button';
      remove.innerHTML = '<svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#x"></use></svg>';
      remove.setAttribute('aria-label', '移除 ' + item.label);
      remove.onclick = () => {
        materials.splice(index, 1);
        renderMaterials();
        (materialsList.querySelectorAll('button')[index] || materialsList.querySelector('button') || fields.path).focus();
      };
      li.append(label, remove);
      materialsList.append(li);
    });
  }

  function addMaterial(item) {
    if (item.path && materials.some(existing => existing.path === item.path)) return true;
    if (materials.length >= MAX_MATERIALS) {
      status.textContent = `最多可选择 ${MAX_MATERIALS} 项参考物料`;
      return false;
    }
    materials.push(item);
    status.textContent = '';
    renderMaterials();
    return true;
  }

  function addPath() {
    const path = fields.path.value.trim();
    if (path && addMaterial({label: path, path})) fields.path.value = '';
  }

  fields.count.onchange = () => {
    currentRoles().forEach((role, index) => { draftRoles[index] = role; });
    renderRoles();
  };
  fields.project.onchange = () => {
    if (fields.project.value) addMaterial({label: fields.project.selectedOptions[0].text, path: fields.project.value});
    fields.project.value = '';
  };
  fields.path.onkeydown = event => {
    if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); addPath(); }
  };
  form.querySelector('[data-add]').onclick = addPath;
  form.querySelector('[data-browse]').onclick = async () => {
    const path = await chooseProjectDirectory(projects);
    if (path && dialog.open) addMaterial({label: path, path});
  };
  form.querySelector('[data-attach]').onclick = () => fields.files.click();
  fields.files.onchange = () => {
    for (const file of fields.files.files) {
      if (!addMaterial({label: file.name, file})) break;
    }
    fields.files.value = '';
  };

  async function run(kind) {
    if (action) return;
    for (const name of ['topic', 'goal', 'count']) if (!fields[name].reportValidity()) return;
    if (!fields.model.value) {
      status.textContent = '请先在模型设置中配置一个可用模型。';
      return;
    }
    if (fields.path.value.trim() && !addMaterial({label: fields.path.value.trim(), path: fields.path.value.trim()})) return;
    fields.path.value = '';
    action = kind;
    const payload = {
      topic: fields.topic.value, goal: fields.goal.value, model_id: fields.model.value,
      count: fields.count.valueAsNumber, max_rounds: fields.rounds.valueAsNumber,
      concurrency: fields.concurrency.valueAsNumber, roles: currentRoles(),
    };
    fieldset.disabled = submit.disabled = true;
    close.disabled = cancel.disabled = kind === 'create';
    status.textContent = kind === 'create' ? '正在启动讨论…' : '正在生成角色…';
    try {
      for (const material of materials) {
        if (!material.path) material.path = (await discussions.upload(material.file)).path;
        if (!dialog.open) return;
      }
      payload.materials = materials.map(material => material.path);
      if (kind === 'generate') {
        const roles = await discussions.generate(payload);
        if (dialog.open) {
          renderRoles(roles);
          status.textContent = '角色已生成，可以逐项修改。';
        }
      } else {
        const state = await discussions.create(payload);
        dialog.close();
        onCreate(state);
      }
    } catch (error) {
      if (dialog.open) status.textContent = error.message;
    } finally {
      action = '';
      fieldset.disabled = submit.disabled = close.disabled = cancel.disabled = false;
    }
  }
  form.querySelector('[data-generate]').onclick = () => run('generate');
  form.onsubmit = event => { event.preventDefault(); run('create'); };
  close.onclick = cancel.onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => { if (action === 'create') event.preventDefault(); });
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  renderRoles();
  dialog.showModal();
}
