const schemaExample = {
  type: 'object',
  properties: {label: {type: 'string'}, score: {type: 'number'}},
  required: ['label', 'score'],
};
const api = '/api/auxiliary-models';

export function mountAuxiliaryModels(panel, request, post) {
  panel.innerHTML = `
    <div class="model-settings-layout auxiliary-layout">
      <section class="model-provider-pane" aria-label="其他模型服务">
        <button type="button" class="settings-secondary auxiliary-add" data-add>＋ 新增服务</button>
        <p class="settings-note">由指定功能调用</p>
        <ul class="model-provider-list" data-services></ul>
        <p class="settings-note" data-empty>尚未配置服务。</p>
      </section>
      <div class="model-detail-pane">
        <form class="settings-form auxiliary-form" hidden>
          <fieldset aria-labelledby="auxiliary-form-title">
            <h2 id="auxiliary-form-title" data-title>新增服务</h2>
            <label>名称<input name="name" maxlength="80" required placeholder="Decision"></label>
            <label>调用方式<select name="protocol"><option value="http-json">HTTP JSON（POST）</option></select></label>
            <label>请求地址<input type="url" name="endpoint" required placeholder="https://decision.example.com/v1/classify"></label>
            <label>认证<select name="auth"><option value="none">无认证</option><option value="bearer">Bearer token</option></select></label>
            <label data-token hidden>密钥<input type="password" name="token" maxlength="4096" autocomplete="new-password"></label>

            <h3>输入与输出</h3>
            <div class="auxiliary-contract">
              <label>输入 JSON 样例<textarea name="input" rows="7" spellcheck="false" required></textarea></label>
              <label>输出 JSON Schema<textarea name="output_schema" rows="7" spellcheck="false" required></textarea></label>
            </div>
            <div class="auxiliary-test-row">
              <button type="button" class="settings-secondary" data-test>测试输入与输出</button>
            </div>
            <div class="auxiliary-footer">
              <button type="button" class="settings-secondary auxiliary-delete" data-delete hidden>删除服务</button>
              <button type="button" class="settings-secondary" data-cancel>取消</button>
              <button class="settings-save">保存服务</button>
            </div>
          </fieldset>
        </form>
        <p class="settings-note auxiliary-message" role="status"></p>
      </div>
    </div>`;
  const find = selector => panel.querySelector(selector);
  const form = find('form');
  const field = name => form.elements.namedItem(name);
  const list = find('[data-services]');
  const add = find('[data-add]');
  const status = find('[role=status]');
  let services = [], editing = null, busy = false;

  function render() {
    find('[data-empty]').hidden = services.length > 0;
    list.replaceChildren(...services.map(service => {
      const row = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'model-provider-option';
      button.setAttribute('aria-pressed', String(editing?.id === service.id));
      button.disabled = busy;
      const name = document.createElement('strong');
      name.textContent = service.name;
      const protocol = document.createElement('small');
      protocol.textContent = 'HTTP JSON';
      button.append(name, protocol);
      button.onclick = () => open(service, true);
      row.append(button);
      return row;
    }));
  }

  function open(service, focus = false) {
    editing = service;
    find('[data-title]').textContent = service ? '编辑服务' : '新增服务';
    find('[data-delete]').hidden = !service;
    for (const name of ['name', 'endpoint', 'auth', 'protocol']) {
      field(name).value = service?.[name] ?? ({auth: 'none', protocol: 'http-json'}[name] || '');
    }
    field('token').value = '';
    field('token').placeholder = service?.has_token ? '已保存，留空保留' : '输入 Bearer token';
    field('input').value = JSON.stringify(service?.input ?? {text: '依赖安装失败'}, null, 2);
    field('output_schema').value = JSON.stringify(service?.output_schema ?? schemaExample, null, 2);
    find('[data-token]').hidden = field('auth').value !== 'bearer';
    form.hidden = false;
    find('.auxiliary-test-row').append(status);
    status.textContent = '';
    render();
    if (focus) field('name').focus();
  }

  function close() {
    form.hidden = true;
    form.after(status);
    field('token').value = '';
    editing = null;
    render();
  }

  function values() {
    const payload = Object.fromEntries(new FormData(form));
    for (const [name, label] of [['input', '输入 JSON 样例'], ['output_schema', '输出 JSON Schema']]) {
      try {
        payload[name] = JSON.parse(payload[name]);
      } catch {
        throw new Error(label + '的 JSON 格式无效');
      }
    }
    return {...payload, id: editing?.id ?? null};
  }

  async function perform(operation, pending) {
    if (busy) return;
    busy = true;
    form.querySelector('fieldset').disabled = add.disabled = true;
    list.querySelectorAll('button').forEach(button => { button.disabled = true; });
    status.textContent = pending;
    try {
      status.textContent = await operation();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      form.querySelector('fieldset').disabled = add.disabled = false;
      list.querySelectorAll('button').forEach(button => { button.disabled = false; });
      busy = false;
    }
  }

  add.onclick = () => open(null, true);
  find('[data-cancel]').onclick = () => {
    close();
    status.textContent = '';
    add.focus();
  };
  field('auth').onchange = () => { find('[data-token]').hidden = field('auth').value !== 'bearer'; };
  form.oninput = () => { status.textContent = ''; };
  form.onsubmit = event => {
    event.preventDefault();
    return submit(false);
  };
  find('[data-test]').onclick = () => form.reportValidity() && submit(true);
  find('[data-delete]').onclick = () => {
    if (!editing || !confirm('确定删除此服务？')) return;
    const id = editing.id;
    return perform(async () => {
      await request(api + '/' + encodeURIComponent(id), {method: 'DELETE'});
      services = services.filter(service => service.id !== id);
      close();
      return '服务已删除';
    }, '正在删除…').then(() => { if (form.hidden) add.focus(); });
  };

  async function submit(test) {
    let payload;
    try {
      payload = values();
    } catch (error) {
      status.textContent = error.message;
      return;
    }
    await perform(async () => {
      if (test) {
        await post(api + '/test', payload);
        return '响应符合约定';
      }
      const {service} = await post(api, payload);
      services = services.some(item => item.id === service.id)
        ? services.map(item => item.id === service.id ? service : item)
        : [...services, service];
      open(service);
      return '服务已保存';
    }, test ? '正在测试…' : '正在保存…');
    if (!form.closest('[hidden]')) find(test ? '[data-test]' : '.settings-save').focus();
  }

  return () => perform(async () => {
    const data = await request(api);
    const initial = data.services.find(service => service.id === editing?.id) || data.services[0];
    services = data.services;
    if (initial) open(initial);
    else close();
    return '';
  }, '正在读取服务…');
}
