import {createChanges} from './changes.js';
import {createGallery} from './gallery.js';
import {createAgent} from './agent.js';
import {createSketch} from './sketch.js';
import {button, element, icon, json, request} from './ui.js';

export const name = 'creation';
export const inject = ['navigation.ui', 'message.renderer', 'chat.runOptions', 'kkapps.preview'];

function editor(project, catalog, ctx, signal) {
  const template = catalog.templates[project.template];
  const page = element('div', 'creation-editor');
  const body = element('div', 'creation-workspace');
  const notes = element('div', 'creation-materials');
  const title = element('input', 'creation-project-title');
  title.value = project.title;
  title.maxLength = 100;
  title.setAttribute('aria-label', '项目名称');
  const saveStatus = element('span', 'creation-save-status', '已保存');
  saveStatus.setAttribute('role', 'status');
  const saveButton = button('保存');
  const heading = element('header', 'creation-project-heading');
  const meta = element('div', 'creation-save-controls');
  meta.append(icon(template.icon), template.label + '项目', saveStatus, saveButton);
  heading.append(meta, title);
  const tabs = element('div', 'creation-tabs');
  const sheet = element('div', 'creation-sheet');
  notes.append(heading, tabs, sheet);
  const areas = [];
  let selected = 0;
  let version = 0;
  let saved = 0;
  let saving;
  let timer;

  function changed() {
    version++;
    saveStatus.textContent = '有改动待保存';
    clearTimeout(timer);
    timer = setTimeout(() => save().catch(() => {}), 500);
  }

  function save() {
    clearTimeout(timer);
    if (version === saved) return Promise.resolve();
    saving ??= (async () => {
      saveStatus.textContent = '正在保存…';
      while (version !== saved) {
        const writing = version;
        const payload = {title: project.title, notes: project.notes, strokes: project.strokes, revision: project.revision};
          const result = await request('/' + project.id, json('PUT', payload));
        project.revision = result.revision;
        saved = writing;
      }
      saveStatus.textContent = '已保存';
    })().catch(error => {
      saveStatus.textContent = error.message;
      throw error;
    }).finally(() => { saving = null; });
    return saving;
  }

  title.oninput = () => { project.title = title.value; changed(); };
  saveButton.onclick = () => save().catch(() => {});
  for (const [index, label] of template.sections.entries()) {
    const section = element('label', 'creation-note');
    const textarea = element('textarea');
    textarea.value = project.notes[index];
    textarea.rows = template.sections.length === 1 ? 8 : 2;
    textarea.maxLength = 16000;
    textarea.placeholder = '在这里记录想法…';
    textarea.onfocus = () => { selected = index; };
    textarea.oninput = () => { project.notes[index] = textarea.value; changed(); };
    areas.push(textarea);
    section.append(element('span', '', label), textarea);
    sheet.append(section);
  }
  const sketch = createSketch(project, catalog.colors, changed);
  const changes = createChanges(project, template, areas, save, () => version !== saved, show);
  notes.append(sketch.section, changes.panel);
  function show(key) {
    sheet.hidden = key !== 'notes';
    sketch.section.hidden = key === 'changes';
    changes.panel.hidden = key !== 'changes';
    for (const tab of tabs.children) tab.setAttribute('aria-pressed', String(tab.dataset.key === key));
    notes.scrollTop = 0;
    if (narrow.matches && !agent.pane.hidden) toggleAgent(false);
  }
  for (const [key, label] of [['notes', '项目内容'], ['sketch', '草图'], ['changes', '修改记录']]) {
    const tab = button(label, 'creation-tab');
    tab.dataset.key = key;
    tab.onclick = () => {
      show(key);
      if (key === 'changes') changes.history();
    };
    tabs.append(tab);
  }

  const agent = createAgent({
    project, template, signal, changes,
    renderer: ctx.get('message.renderer'), runOptions: ctx.get('chat.runOptions'),
    previewService: ctx.get('kkapps.preview'),
    async prepare() {
      const snapshot = version;
      await save();
      const path = await sketch.attachment();
      if (snapshot !== version || saved !== snapshot) throw new Error('项目内容刚刚更新，请重新发送。');
      return {id: project.id, revision: project.revision, sketch: path};
    },
    insert(answer) {
      const field = areas[selected];
      const next = [field.value, answer].filter(Boolean).join('\n\n');
      if (next.length > field.maxLength) {
        saveStatus.textContent = '这节笔记空间不足，可以复制回复到其他章节。';
        return;
      }
      project.notes[selected] = field.value = next;
      if (narrow.matches) {
        toggleAgent(false);
      }
      field.focus();
      field.setSelectionRange(next.length, next.length);
      changed();
    },
  });

  const bar = element('header', 'rail-page-heading creation-project-bar');
  const back = button('创作中心', 'rail-page-action', 'arrow-left');
  back.onclick = () => ctx.get('navigation.ui').open('creation');
  const breadcrumb = element('div', 'creation-breadcrumb');
  const caption = element('span', '', project.title);
  title.addEventListener('input', () => { caption.textContent = title.value; });
  breadcrumb.append(back, icon('chevron-right'), caption);
  const toggle = button('打开 KKBot', 'rail-page-action', 'panel-left');
  breadcrumb.prepend(toggle);
  bar.append(breadcrumb);
  toggle.setAttribute('aria-controls', agent.pane.id);
  const narrow = window.matchMedia('(max-width: 830px)');
  function toggleAgent(open) {
    agent.pane.hidden = !open;
    body.classList.toggle('creation-focus-agent', open);
    toggle.setAttribute('aria-expanded', String(open));
    toggle.hidden = open;
    if (open) agent.focus();
    else agent.syncConfirmation();
  }
  toggle.onclick = () => toggleAgent(agent.pane.hidden);
  agent.close.onclick = () => { toggleAgent(false); toggle.focus(); };
  toggleAgent(!narrow.matches);
  show('notes');
  body.append(agent.pane, bar, notes);
  page.append(body);
  signal.addEventListener('abort', () => clearTimeout(timer), {once: true});
  return {page, save, dirty: () => version !== saved, sync: agent.syncConfirmation};
}

export function apply(ctx) {
  const navigation = ctx.get('navigation.ui');
  const listeners = new AbortController();
  const {signal} = listeners;
  const panel = element('section', 'rail-page creation-page');
  panel.setAttribute('aria-label', '创作中心');
  const header = element('header', 'rail-page-heading');
  const identity = element('div', 'creation-heading-start');
  const back = button('创作中心', 'rail-page-action', 'arrow-left');
  back.onclick = () => navigation.open('creation');
  const heading = element('h1', '', '创作中心');
  identity.append(back, heading);
  const actions = element('div', 'creation-heading-actions');
  const add = button('新建项目', 'rail-page-action creation-primary', 'plus');
  actions.append(add);
  header.append(identity, actions);
  const status = element('p', 'creation-status');
  status.setAttribute('role', 'status');
  const gallery = element('div', 'creation-gallery');
  const editors = new Map();
  panel.append(header, status, gallery);
  let routeVersion = 0;
  let currentKey;
  let catalog;

  const create = element('dialog', 'creation-dialog');
  create.setAttribute('aria-labelledby', 'creation-new-title');
  const form = element('form');
  const dialogTitle = element('h2', '', '新建创作项目');
  dialogTitle.id = 'creation-new-title';
  const templates = element('fieldset', 'creation-templates');
  const projectName = element('label', 'creation-name-label', '项目名称');
  const input = element('input');
  input.required = true;
  input.maxLength = 100;
  input.placeholder = '输入项目名称';
  projectName.append(input);
  const error = element('p', 'creation-status');
  error.setAttribute('role', 'status');
  const footer = element('div', 'creation-dialog-actions');
  const cancel = button('取消');
  const submit = button('创建项目', 'rail-page-action creation-primary');
  submit.type = 'submit';
  cancel.onclick = () => create.close();
  footer.append(cancel, submit);
  form.append(dialogTitle, templates, projectName, error, footer);
  create.append(form);
  panel.append(create);

  function newProject() {
    form.reset();
    error.textContent = '';
    templates.replaceChildren(element('legend', '', '选择模板'));
    for (const [id, template] of Object.entries(catalog.templates)) {
      const option = element('label', 'creation-template');
      const radio = element('input');
      radio.type = 'radio';
      radio.name = 'template';
      radio.value = id;
      radio.required = true;
      radio.checked = id === 'blank';
      const caption = element('span');
      caption.append(element('strong', '', template.label), element('small', '', template.summary));
      option.append(radio, icon(template.icon), caption);
      templates.append(option);
    }
    create.showModal();
    input.focus();
  }
  add.onclick = newProject;
  form.onsubmit = async event => {
    event.preventDefault();
    submit.disabled = true;
    error.textContent = '';
    try {
      const project = await request('', json('POST', {
        title: input.value.trim(), template: new FormData(form).get('template'),
      }));
      create.close();
      navigation.open('creation', '/' + project.id);
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      submit.disabled = false;
    }
  };

  const projects = createGallery(gallery, editors, newProject);

  async function route() {
    const [destination, id] = location.hash.slice(1).split('/');
    const showing = destination === 'creation';
    const key = showing ? id || '' : null;
    if (currentKey === key) return;
    const previous = editors.get(currentKey);
    const pending = previous?.save().catch(() => {});
    if (previous) {
      previous.page.hidden = true;
      previous.sync();
    }
    currentKey = key;
    const token = ++routeVersion;
    if (!showing) {
      if (create.open) create.close();
      return;
    }
    gallery.hidden = Boolean(id);
    back.hidden = !id;
    heading.hidden = Boolean(id);
    header.hidden = Boolean(id);
    panel.classList.toggle('creation-open', Boolean(id));
    add.hidden = Boolean(id);
    add.disabled = !catalog;
    status.textContent = '正在读取项目…';
    try {
      if (!catalog || !id) {
        await pending;
        const result = await request('', {signal});
        if (token !== routeVersion) return;
        catalog = result;
        add.disabled = false;
      }
      if (!id) {
        projects.show(catalog);
      } else {
        let view = editors.get(id);
        if (!view) {
          const project = await request('/' + encodeURIComponent(id), {signal});
          if (token !== routeVersion) return;
          view = editor(project, catalog, ctx, signal);
          editors.set(id, view);
          panel.append(view.page);
        }
        view.page.hidden = false;
        view.sync();
      }
      status.textContent = '';
    } catch (error) {
      if (token === routeVersion && !signal.aborted) {
        header.hidden = false;
        status.textContent = error.message;
      }
    }
  }

  window.addEventListener('hashchange', route, {signal});
  window.addEventListener('beforeunload', event => {
    if ([...editors.values()].some(view => view.dirty())) {
      event.preventDefault();
      event.returnValue = '';
    }
  }, {signal});
  ctx.onDispose(navigation.register({id: 'creation', panel,
    ownChat: () => Boolean(location.hash.split('/')[1]),
    context: projects.context,
  }));
  ctx.onDispose(() => listeners.abort());
  route();
}
