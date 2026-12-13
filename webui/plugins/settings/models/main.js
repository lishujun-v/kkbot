import {mountAuxiliaryModels} from './auxiliary.js';

export const name = 'settings-models';
export const inject = ['dom', 'settings.ui'];
export function apply(ctx) {
  const $ = ctx.get('dom').byId;
  const panel = document.createElement('section');
  panel.className = 'model-settings';
  panel.innerHTML = `
    <div class="model-tabs" role="tablist" aria-label="模型类型">
      <button type="button" id="main-model-tab" role="tab" aria-controls="main-model-panel" aria-selected="true">主模型</button>
      <button type="button" id="other-model-tab" role="tab" aria-controls="other-model-panel" aria-selected="false" tabindex="-1">其他模型</button>
    </div>
    <div id="main-model-panel" role="tabpanel" aria-labelledby="main-model-tab">
    <div class="model-settings-layout">
      <section class="model-provider-pane" aria-labelledby="provider-list-title">
        <div class="settings-list-head">
          <h2 id="provider-list-title">服务商</h2>
          <button type="button" id="provider-add" class="settings-secondary" aria-haspopup="dialog">新增</button>
        </div>
        <ul id="provider-list" class="model-provider-list"></ul>
        <p id="provider-empty" class="settings-note" hidden>尚未添加服务商</p>
        <button type="button" id="provider-edit" class="settings-secondary" hidden>编辑服务商</button>
        <form id="provider-form" class="settings-form model-settings-form" hidden>
          <h3 id="provider-form-title"></h3>
          <label>名称<input id="provider-name" required placeholder="例如：我的模型网关"></label>
          <label>协议<select id="provider"><option value="openai">OpenAI 兼容</option><option value="anthropic">Anthropic 兼容</option></select></label>
          <label>Base URL<input id="base-url" type="url" required placeholder="https://"></label>
          <label>API Key<input id="api-key" type="password" autocomplete="off" placeholder="请输入 API Key"></label>
          <div class="model-actions">
            <button type="submit" class="settings-save">保存</button>
            <button type="button" id="provider-cancel" class="settings-secondary">取消</button>
            <button type="button" id="provider-delete" class="settings-secondary">删除</button>
          </div>
        </form>
      </section>
      <section class="model-detail-pane" aria-labelledby="model-list-title">
        <div class="settings-list-head">
          <div class="model-detail-heading">
            <h2 id="model-list-title">模型</h2>
            <p id="model-provider-summary" class="settings-note"></p>
          </div>
          <button type="button" id="profile-add" class="settings-save" hidden>新增模型</button>
        </div>
        <form id="settings-form" class="settings-form model-settings-form" hidden>
          <h3 id="profile-form-title"></h3>
          <label>模型名称<input id="model" required placeholder="例如 gpt-4o-mini"></label>
          <label id="model-provider-field">所属服务商<select id="model-provider"></select></label>
          <div class="model-parameter-fields">
            <label>上下文窗口（tokens）<input id="context-window" type="number" min="256" max="10000000" placeholder="默认预算"></label>
            <label>最大输出（max_tokens）<input id="max-tokens" type="number" min="1" max="1000000" placeholder="服务默认值"></label>
            <label>温度（temperature）<input id="temperature" type="number" min="0" max="2" step="0.01" placeholder="服务默认值"></label>
            <label>图片输入<select id="model-vision" aria-describedby="model-vision-note"><option value="false">不支持 / 未启用</option><option value="true">支持图片输入</option></select></label>
          </div>
          <p id="model-vision-note" class="settings-note">请根据模型实际能力启用图片输入。未启用时图片仅作为文件交给工具处理。</p>
          <div class="model-actions">
            <button class="settings-save">保存模型</button>
            <button type="button" id="profile-cancel" class="settings-secondary">取消</button>
          </div>
        </form>
        <div id="profile-list" class="model-list"></div>
      </section>
    </div>
      <p id="settings-message" class="model-message" role="status"></p>
      <dialog id="provider-dialog" aria-labelledby="provider-form-title">
        <p id="provider-dialog-message" class="model-message" role="status"></p>
      </dialog>
    </div>
    <div id="other-model-panel" role="tabpanel" aria-labelledby="other-model-tab" hidden></div>`;
  let profiles = [], providers = [], activeProfile = '', reasoningEfforts = [];
  let selectedProvider = '', editingProvider = '', editingProfile = '';
  let profileEditorTrigger, providerEditorTrigger;
  const protocolLabel = {openai:'OpenAI 兼容', anthropic:'Anthropic 兼容'};
  const effortByModel = new Map();
  const effortBadge = document.createElement('span');
  effortBadge.className = 'model-effort-badge';
  effortBadge.hidden = true;
  $('model-picker-value').after(effortBadge);
  ctx.onDispose(() => effortBadge.remove());
  const tokenFormat = new Intl.NumberFormat('zh-CN');
  function selectedEffort(profile) {
    const options = profile?.reasoning;
    if (!options) return;
    return options.levels.find(level => level.id === effortByModel.get(profile.id))
      ?? options.levels.find(level => level.id === options.default);
  }
  const defaults = {openai:'https://api.openai.com/v1', anthropic:'https://api.anthropic.com/v1'};
  async function request(url, options) { const response = await fetch(url, options); const data = await response.json(); if (!response.ok) throw new Error(data.error || '操作失败'); return data; }
  const post = (url, value) => request(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(value)});
  const mainPanel = panel.querySelector('#main-model-panel');
  const otherPanel = panel.querySelector('#other-model-panel');
  const providerDialog = panel.querySelector('#provider-dialog');
  const providerForm = panel.querySelector('#provider-form');
  const providerPane = providerForm.parentElement;
  const providerSubmit = providerForm.querySelector('[type=submit]');
  const tabs = [...panel.querySelectorAll('[role=tab]')];
  const refreshAuxiliary = mountAuxiliaryModels(otherPanel, request, post);
  let loadedAuxiliary = false;
  function selectTab(index) {
    tabs.forEach((tab, position) => {
      tab.setAttribute('aria-selected', String(position === index));
      tab.tabIndex = position === index ? 0 : -1;
    });
    mainPanel.hidden = index !== 0;
    otherPanel.hidden = index !== 1;
    if (index === 1 && !loadedAuxiliary) {
      loadedAuxiliary = true;
      refreshAuxiliary();
    }
  }
  tabs.forEach((tab, index) => {
    tab.onclick = () => selectTab(index);
    tab.onkeydown = event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index;
      selectTab(next);
      tabs[next].focus();
    };
  });
  function renderModelPicker() {
    const select = $('model-select'), menu = $('model-picker-menu');
    const selected = profiles.find(p => p.id === select.value);
    $('model-picker-value').textContent = selected?.model || '请先配置模型';
    const trigger = $('model-picker-label');
    const modelLabel = selected ? `选择模型，当前 ${selected.model}` : '选择模型';
    trigger.setAttribute('aria-label', modelLabel);
    menu.replaceChildren();
    const hasEffort = Boolean(selected?.reasoning) && reasoningEfforts.length > 0;
    effortBadge.hidden = !hasEffort;
    if (hasEffort) {
      const available = selected.reasoning.levels;
      const field = document.createElement('div');
      field.className = 'model-effort-field';
      field.innerHTML = `
        <div class="model-effort-heading">
          <label for="model-effort">推理强度</label>
          <strong class="model-effort-value"></strong>
          <button type="button" class="model-effort-reset">恢复默认</button>
        </div>
        <div class="model-effort-slider">
          <div class="model-effort-track" aria-hidden="true"><div class="model-effort-fill"></div></div>
          <input id="model-effort" type="range" min="0" step="1">
        </div>
        <div class="model-effort-footer"><span></span></div>`;
      const slider = field.querySelector('input');
      const display = field.querySelector('.model-effort-value');
      const budgetLabel = field.querySelector('.model-effort-footer span');
      const reset = field.querySelector('.model-effort-reset');
      const scale = reasoningEfforts.length;
      slider.min = available.length ? 1 : 0;
      slider.max = available.length;
      slider.disabled = available.length <= 1;
      field.style.setProperty('--effort-start', available.length ? 1 / scale : 0);
      field.style.setProperty('--effort-limit', available.length / scale);
      if (available.length < scale) {
        const hint = document.createElement('span');
        hint.id = 'model-effort-limit';
        hint.textContent = available.length ? `最高可选：${available.at(-1).label}` : '最大输出不足以启用推理预算';
        budgetLabel.after(hint);
        slider.setAttribute('aria-describedby', hint.id);
      }
      function syncEffort() {
        const effort = selectedEffort(selected);
        const position = available.indexOf(effort) + 1;
        const label = effort?.label || '默认';
        const description = effort?.tokens == null ? '由服务分配预算' : `${tokenFormat.format(effort.tokens)} tokens`;
        slider.value = position;
        slider.setAttribute('aria-valuetext', `${label}，${description}`);
        field.style.setProperty('--effort-position', position / scale);
        field.dataset.effort = effortBadge.dataset.effort = effort?.id || '';
        display.textContent = effortBadge.textContent = label;
        effortBadge.title = '推理强度 · ' + label;
        trigger.setAttribute('aria-label', `${modelLabel}，${effortBadge.title}`);
        budgetLabel.textContent = effort ? description : '';
        reset.disabled = (effort?.id ?? null) === selected.reasoning.default;
      }
      slider.oninput = () => {
        const level = available[slider.valueAsNumber - 1];
        effortByModel.set(selected.id, level.id);
        syncEffort();
      };
      slider.onchange = () => select.dispatchEvent(new CustomEvent('run-settings-change', {
        detail:{reasoning_effort:selectedEffort(selected)?.id ?? null},
      }));
      reset.onclick = () => {
        effortByModel.delete(selected.id);
        syncEffort();
        select.dispatchEvent(new CustomEvent('run-settings-change', {detail:{reasoning_effort:selectedEffort(selected)?.id ?? null}}));
        if (slider.disabled) trigger.focus();
        else slider.focus();
      };
      syncEffort();
      menu.append(field);
    }
    if (!profiles.length) {
      const empty = document.createElement('p'); empty.className = 'model-picker-empty'; empty.textContent = '请在设置中添加模型'; menu.append(empty); return;
    }
    const groups = new Map();
    for (const profile of profiles) {
      const provider = providers.find(item => item.id === profile.provider_id);
      const key = provider?.id || `legacy:${profile.provider || 'unknown'}`;
      if (!groups.has(key)) groups.set(key, {label:provider?.name || profile.provider || '其他服务商', profiles:[]});
      groups.get(key).profiles.push(profile);
    }
    for (const group of groups.values()) {
      const section = document.createElement('details'); section.className = 'model-picker-group';
      const heading = document.createElement('summary'); heading.textContent = group.label; section.append(heading);
      for (const profile of group.profiles) {
        const button = document.createElement('button'); button.type = 'button'; button.className = 'model-picker-option';
        button.textContent = profile.model; button.setAttribute('aria-pressed', String(profile.id === select.value));
        button.onclick = () => {
          const changed = select.value !== profile.id;
          select.value = profile.id;
          renderModelPicker();
          if (changed) select.dispatchEvent(new CustomEvent('run-settings-change', {
            detail:{model_id:profile.id, reasoning_effort:selectedEffort(profile)?.id ?? null},
          }));
          const slider = $('model-effort');
          if (!slider) closeModelPicker();
          else if (slider.disabled) $('model-picker-label').focus();
          else slider.focus();
        };
        section.append(button);
      }
      menu.append(section);
    }
  }
  async function loadProfiles(selected) {
    const [data, providerData] = await Promise.all([request('/api/profiles'), request('/api/providers')]);
    profiles = data.profiles; providers = providerData.providers; activeProfile = data.active_profile || '';
    reasoningEfforts = data.reasoning_efforts || [];
    const select = $('model-select'); select.replaceChildren();
    if (!profiles.length) select.add(new Option('请先配置模型', ''));
    for (const p of profiles) select.add(new Option(p.model, p.id));
    select.value = selected && profiles.some(p => p.id === selected) ? selected : (data.active_profile || profiles[0]?.id || '');
    renderModelPicker();
  }
  function renderProviderList() {
    const list = $('provider-list');
    list.replaceChildren();
    $('provider-empty').hidden = providers.length > 0;
    $('provider-edit').hidden = !selectedProvider;
    if (!providerForm.hidden) syncProviderDelete();
    for (const provider of providers) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'model-provider-option';
      button.setAttribute('aria-pressed', String(provider.id === selectedProvider));
      button.setAttribute('aria-controls', 'profile-list');
      const name = document.createElement('strong');
      name.textContent = provider.name;
      const count = document.createElement('small');
      count.textContent = `${profiles.filter(profile => profile.provider_id === provider.id).length} 个模型`;
      button.append(name, count);
      button.onclick = () => {
        if (provider.id === selectedProvider) return;
        selectedProvider = provider.id;
        closeEditors();
        $('settings-message').textContent = '';
        renderSettings();
        list.querySelector('[aria-pressed="true"]')?.focus();
      };
      item.append(button);
      list.append(item);
    }
  }
  function openProviderEditor(provider, trigger) {
    editingProvider = provider?.id || '';
    providerEditorTrigger = trigger;
    $('provider-form-title').textContent = provider ? '编辑服务商' : '新增服务商';
    $('provider-name').value = provider?.name || '';
    $('provider').value = provider?.provider || 'openai';
    $('base-url').value = provider?.base_url || defaults[$('provider').value];
    $('api-key').value = '';
    $('api-key').required = !provider?.has_api_key;
    $('api-key').placeholder = provider?.has_api_key ? '已保存，留空保留' : '请输入 API Key';
    syncProviderDelete();
    if (!provider) {
      $('provider-dialog-message').textContent = '';
      providerDialog.prepend(providerForm);
      providerForm.hidden = false;
      providerDialog.showModal();
    } else {
      providerForm.hidden = false;
    }
    $('provider-name').focus();
  }
  function syncProviderDelete() {
    const button = $('provider-delete');
    button.hidden = !editingProvider;
    button.disabled = profiles.some(profile => profile.provider_id === editingProvider);
    button.title = button.disabled ? '请先删除该服务商下的模型' : '删除服务商';
  }
  function openProfileEditor(profile, trigger) {
    editingProfile = profile?.id || '';
    profileEditorTrigger = trigger;
    $('profile-form-title').textContent = profile ? '编辑模型' : '新增模型';
    $('model-provider').replaceChildren(...providers.map(provider => new Option(provider.name, provider.id)));
    $('model-provider').value = selectedProvider;
    $('model-provider-field').hidden = !profile || providers.length < 2;
    $('model').value = profile?.model || '';
    $('model-vision').value = String(profile?.vision === true);
    $('context-window').value = profile?.context_window ?? '';
    $('max-tokens').value = profile?.max_tokens ?? '';
    $('temperature').value = profile?.temperature ?? '';
    $('settings-form').hidden = false;
    $('model').focus();
  }
  function closeProviderEditor() {
    providerForm.hidden = true;
    $('api-key').value = '';
    if (providerDialog.open) {
      providerDialog.close();
      providerPane.append(providerForm);
    }
  }
  function closeEditors() {
    closeProviderEditor();
    $('settings-form').hidden = true;
  }
  function renderProfiles() {
    const provider = providers.find(item => item.id === selectedProvider);
    const models = profiles.filter(profile => profile.provider_id === selectedProvider);
    $('model-provider-summary').textContent = provider ? `${provider.name} · ${protocolLabel[provider.provider] || provider.provider}` : '';
    $('profile-add').hidden = !provider;
    const list = $('profile-list');
    list.replaceChildren();
    if (!models.length) {
      const empty = document.createElement('p');
      empty.className = 'model-settings-empty';
      empty.textContent = provider ? '这个服务商还没有模型。' : '添加服务商后，即可配置模型。';
      list.append(empty);
    }
    for (const profile of models) {
      const row = document.createElement('div');
      row.className = 'model-list-row';
      const info = document.createElement('div');
      info.className = 'model-list-info';
      const title = document.createElement('strong');
      title.textContent = profile.model;
      info.append(title);
      if (profile.id === activeProfile) {
        const badge = document.createElement('small');
        badge.className = 'model-default-label';
        badge.textContent = '默认';
        info.append(badge);
      }
      const actions = document.createElement('div');
      actions.className = 'model-list-actions';
      for (const [action, label] of [['edit','编辑'], ['test','测试连接'], ['default','设为默认'], ['delete','删除']]) {
        if (action === 'default' && profile.id === activeProfile) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'settings-secondary';
        button.textContent = label;
        button.dataset.action = action;
        button.dataset.id = profile.id;
        button.setAttribute('aria-label', `${label} ${profile.model}`);
        actions.append(button);
      }
      row.append(info, actions);
      list.append(row);
    }
  }
  function renderSettings() {
    renderProviderList();
    renderProfiles();
  }
  async function reloadSettings(modelSelection = $('model-select').value, providerSelection = selectedProvider) {
    await loadProfiles(modelSelection);
    selectedProvider = providers.find(provider => provider.id === providerSelection)?.id
      || profiles.find(profile => profile.id === activeProfile)?.provider_id
      || providers[0]?.id || '';
    renderSettings();
  }
  async function refresh() {
    loadedAuxiliary = !otherPanel.hidden;
    if (loadedAuxiliary) refreshAuxiliary();
    closeEditors();
    $('settings-message').textContent = '';
    try {
      await reloadSettings();
    } catch (error) {
      $('settings-message').textContent = error.message;
    }
  }
  ctx.onDispose(ctx.get('settings.ui').register({id:'models', label:'模型配置', panel, onOpen:refresh}));
  function closeModelPicker() {
    $('model-picker').open = false;
    $('model-picker-label').focus();
  }
  const closePicker = event => { if (!event.composedPath().includes($('model-picker'))) $('model-picker').open = false; };
  const escapePicker = event => { if (event.key === 'Escape' && $('model-picker').open) closeModelPicker(); };
  document.addEventListener('click', closePicker); document.addEventListener('keydown', escapePicker);
  ctx.onDispose(() => { document.removeEventListener('click', closePicker); document.removeEventListener('keydown', escapePicker); });
  $('provider-add').onclick = () => openProviderEditor(null, $('provider-add'));
  $('provider-edit').onclick = () => openProviderEditor(providers.find(provider => provider.id === selectedProvider), $('provider-edit'));
  function cancelProviderEditor() {
    if (providerDialog.open && providerSubmit.disabled) return;
    closeProviderEditor();
    providerEditorTrigger.focus();
  }
  $('provider-cancel').onclick = cancelProviderEditor;
  providerDialog.oncancel = event => {
    event.preventDefault();
    cancelProviderEditor();
  };
  providerDialog.onkeydown = event => {
    if (event.key !== 'Escape' || event.isComposing) return;
    event.preventDefault();
    event.stopPropagation();
    cancelProviderEditor();
  };
  $('profile-add').onclick = () => openProfileEditor(null, $('profile-add'));
  $('profile-cancel').onclick = () => {
    $('settings-form').hidden = true;
    if (profileEditorTrigger.isConnected) profileEditorTrigger.focus();
    else $('profile-add').focus();
  };
  $('profile-list').onclick = async event => {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    const {action, id} = button.dataset;
    if (action === 'edit') {
      openProfileEditor(profiles.find(profile => profile.id === id), button);
      return;
    }
    await profileAction(action, id, button);
  };
  $('provider').onchange = () => {
    const previous = providers.find(provider => provider.id === editingProvider);
    $('base-url').value = defaults[$('provider').value];
    $('api-key').value = '';
    $('api-key').required = !(previous?.has_api_key && previous.provider === $('provider').value);
    $('api-key').placeholder = $('api-key').required ? '请输入 API Key' : '已保存，留空保留';
  };
  providerForm.onsubmit = async event => {
    event.preventDefault();
    if (providerSubmit.disabled) return;
    const name = $('provider-name').value.trim();
    const adding = providerDialog.open;
    const message = $(adding ? 'provider-dialog-message' : 'settings-message');
    await withSettingsFeedback(providerSubmit, async () => {
      const result = await post('/api/providers', {
        id:editingProvider || null, name, provider:$('provider').value,
        base_url:$('base-url').value, api_key:$('api-key').value,
      });
      if (adding) {
        providers = result.providers;
        selectedProvider = name;
        closeEditors();
        renderSettings();
        $('provider-list').querySelector('[aria-pressed="true"]')?.focus();
        $('settings-message').textContent = '服务商已保存';
        return '';
      }
      await reloadSettings($('model-select').value, name);
      closeEditors();
      $('provider-edit').focus();
      return '服务商已保存';
    }, adding ? '正在保存…' : '', '', message);
  };
  $('provider-delete').onclick = async event => {
    if (!editingProvider || !confirm('确定删除此服务商？')) return;
    await withSettingsFeedback(event.currentTarget, async () => {
      await request('/api/providers/'+encodeURIComponent(editingProvider), {method:'DELETE'});
      await reloadSettings();
      closeEditors();
      $('provider-add').focus();
      return '服务商已删除';
    });
  };
  $('settings-form').onsubmit = async event => {
    event.preventDefault();
    const providerId = $('model-provider').value;
    const value = {id:editingProfile || null, provider_id:providerId, model:$('model').value, vision:$('model-vision').value === 'true'};
    for (const [field, element] of [['context_window','context-window'],['max_tokens','max-tokens'],['temperature','temperature']]) {
      value[field] = $(element).value === '' ? null : Number($(element).value);
    }
    await withSettingsFeedback(event.submitter, async () => {
      const data = await post('/api/profiles', value);
      await reloadSettings(data.active_profile, providerId);
      $('settings-form').hidden = true;
      $('profile-add').focus();
      return '模型已保存';
    });
  };
  async function withSettingsFeedback(button, operation, pending = '', prefix = '', message = $('settings-message')) {
    message.textContent = pending;
    if (button) button.disabled = true;
    try {
      message.textContent = await operation();
    } catch (error) {
      message.textContent = prefix + error.message;
    } finally {
      if (button) button.disabled = false;
    }
  }
  async function profileAction(action, id, button) {
    if (action === 'delete' && !confirm('确定删除此模型？')) return;
    const modelName = profiles.find(profile => profile.id === id).model;
    await withSettingsFeedback(button, async () => {
      const suffix = action === 'delete' ? '' : '/' + action;
      const result = await request('/api/profiles/' + encodeURIComponent(id) + suffix, {method:action === 'delete' ? 'DELETE' : 'POST'});
      if (action !== 'test') {
        const keepFocus = button === document.activeElement;
        await reloadSettings(result.active_profile);
        if (action === 'delete' && editingProfile === id) $('settings-form').hidden = true;
        if (keepFocus) $('profile-add').focus();
      }
      return ({test:`${modelName} 连接成功`, default:`${modelName} 已设为默认模型`, delete:`${modelName} 已删除`})[action];
    }, action === 'test' ? `正在测试 ${modelName}…` : '', `${modelName}：`);
  }
  ctx.provide('models', {
    load:loadProfiles,
    reasoningEffort:() => selectedEffort(profiles.find(profile => profile.id === $('model-select').value))?.id,
    setRunSelection(modelId, effort) {
      const id = modelId || activeProfile;
      const profile = profiles.find(profile => profile.id === id);
      const select = $('model-select');
      if (!profile || (select.value === id && (selectedEffort(profile)?.id ?? null) === (effort ?? profile.reasoning?.default ?? null))) return;
      select.value = id;
      if (effort) effortByModel.set(id, effort);
      else effortByModel.delete(id);
      renderModelPicker();
    },
  });
}
