export const name = 'settings-general';
export const inject = ['dom', 'settings.ui'];
const defaults = {send_key:'enter', theme:'system', background_enabled:false, background_image:'', background_blur:0, background_opacity:30, surface_transparency:50};
export function normalizePreferences(data) {
  const validPercentage = value => Number.isInteger(value) && value >= 0 && value <= 100;
  const surface = validPercentage(data?.surface_transparency) ? data.surface_transparency
    : validPercentage(data?.sidebar_transparency) ? data.sidebar_transparency : defaults.surface_transparency;
  return {...defaults, ...data, surface_transparency:surface};
}
export function apply(ctx) {
  const $ = ctx.get('dom').byId;
  const panel = document.createElement('section');
  panel.innerHTML = `<header class="settings-page-head"><h1>通用设置</h1><p>让 kkbot 适应你的工作方式。</p></header>
    <div class="settings-group"><h2>对话</h2><div class="settings-row"><strong>发送消息 <span class="setting-help" tabindex="0" aria-label="选择发送消息的快捷键" data-tip="选择输入框中发送消息的快捷键。">!</span></strong><label class="settings-inline-label"><span class="visually-hidden">发送消息快捷键</span><select id="send-key"><option value="enter">Enter 发送</option><option value="mod-enter">⌘ / Ctrl + Enter 发送</option></select></label></div></div>
    <div class="settings-group"><h2>外观</h2><div class="settings-row"><strong>主题 <span class="setting-help" tabindex="0" aria-label="跟随系统自动切换主题" data-tip="跟随系统会根据设备外观自动切换。">!</span></strong><label class="settings-inline-label"><span class="visually-hidden">主题</span><select id="appearance"><option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></select></label></div><label class="surface-transparency">组件透明度 <output id="surface-transparency-value"></output><input id="surface-transparency" type="range" min="0" max="100"><span class="settings-note">数值越大，组件背景越透明；文字与按钮不受影响。</span></label></div>
    <div class="settings-group"><div class="settings-row"><h2>背景图片 <span class="setting-help" tabindex="0" aria-label="在整个界面显示背景图片" data-tip="图片保存在本机配置中，支持 PNG、JPEG、WebP 和 GIF，最大 20 MB。">!</span></h2><label class="setting-check"><input id="background-enabled" type="checkbox">启用</label></div>
    <div id="background-controls"><input id="background-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden><button type="button" id="background-preview" class="background-preview" aria-label="选择背景图片"><img id="background-preview-image" alt="" hidden><span id="background-preview-empty" class="background-preview-empty" aria-hidden="true"><svg viewBox="0 0 48 48" fill="none"><rect x="6" y="8" width="36" height="32" rx="5" stroke="currentColor" stroke-width="2"/><circle cx="17" cy="18" r="3" stroke="currentColor" stroke-width="2"/><path d="m8 34 10-10 7 7 5-5 10 10" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg><span>暂无背景图片</span></span><span id="background-preview-label" class="background-preview-label">选择图片</span></button><p class="background-message" id="background-message" role="status" aria-live="polite"></p><label>模糊程度 <output id="blur-value"></output><input id="background-blur" type="range" min="0" max="30"></label><label>图片可见度 <output id="opacity-value"></output><input id="background-opacity" type="range" min="0" max="100"></label>
    </div></div>
    <div class="settings-group"><h2>工作空间</h2><strong>默认工作目录 <span class="setting-help" tabindex="0" aria-label="默认工作目录说明" data-tip="会话文件和工作数据保存在此目录。">!</span></strong><code class="settings-path" id="settings-workspace">正在加载…</code></div><p class="settings-note" id="general-message" role="status"></p>`;
  let preferences = {...defaults};
  const ranges = [['background-blur','background_blur','blur-value','px'], ['background-opacity','background_opacity','opacity-value','%'], ['surface-transparency','surface_transparency','surface-transparency-value','%']];
  const media = matchMedia('(prefers-color-scheme: dark)');
  function applyAppearance() {
    document.documentElement.dataset.theme = preferences.theme === 'system' ? (media.matches ? 'dark' : 'light') : preferences.theme;
    const app = document.querySelector('.app');
    const hasBackground = Boolean(preferences.background_enabled && preferences.background_image);
    app.classList.toggle('has-background', hasBackground);
    const background = $('workspace-background');
    background.hidden = !hasBackground;
    if (hasBackground) { if (background.getAttribute('src') !== preferences.background_image) background.src = preferences.background_image; }
    else background.removeAttribute('src');
    app.style.setProperty('--wallpaper-blur', `${preferences.background_blur}px`);
    app.style.setProperty('--wallpaper-opacity', preferences.background_opacity / 100);
    document.documentElement.style.setProperty('--surface-opacity', (100 - preferences.surface_transparency) / 100);
  }
  media.addEventListener('change', applyAppearance);
  ctx.onDispose(() => media.removeEventListener('change', applyAppearance));
  function render() {
    $('send-key').value = preferences.send_key; $('appearance').value = preferences.theme;
    $('background-enabled').checked = preferences.background_enabled;
    $('background-controls').hidden = !preferences.background_enabled;
    const image = $('background-preview-image');
    image.hidden = !preferences.background_image;
    $('background-preview-empty').hidden = Boolean(preferences.background_image);
    if (preferences.background_image) { if (image.getAttribute('src') !== preferences.background_image) image.src = preferences.background_image; }
    else image.removeAttribute('src');
    $('background-preview-label').textContent = preferences.background_image ? '更换图片' : '选择图片';
    $('background-preview').setAttribute('aria-label', preferences.background_image ? '更换背景图片' : '选择背景图片');
    for (const [id, key, output, suffix] of ranges) { $(id).value = preferences[key]; $(output).value = `${preferences[key]}${suffix}`; }
    applyAppearance();
  }
  async function save(patch, messageId = 'general-message') {
    const previous = preferences; preferences = {...preferences, ...patch}; render();
    try {
      const response = await fetch('/api/ui-preferences', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(patch)});
      const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || `保存失败（HTTP ${response.status}）`);
      preferences = normalizePreferences(data); render(); $(messageId).textContent = '设置已保存'; $(messageId).dataset.state = 'success';
    } catch (error) { preferences = previous; render(); $(messageId).textContent = error.message || '保存失败，请检查服务连接'; $(messageId).dataset.state = 'error'; }
  }
  async function loadPreference() {
    const response = await fetch('/api/ui-preferences'); if (!response.ok) throw new Error('读取通用设置失败');
    preferences = normalizePreferences(await response.json()); render();
  }
  async function refresh() {
    try { await loadPreference(); $('general-message').textContent = ''; } catch (error) { $('general-message').textContent = error.message; }
    try { const response = await fetch('/api/workspace'); if (!response.ok) throw new Error(); $('settings-workspace').textContent = (await response.json()).workspace; }
    catch (_) { $('settings-workspace').textContent = '读取失败，请检查服务连接'; }
  }
  ctx.onDispose(ctx.get('settings.ui').register({id:'general', label:'通用设置', panel, onOpen:refresh}));
  $('send-key').onchange = e => save({send_key:e.target.value});
  $('appearance').onchange = e => save({theme:e.target.value});
  $('background-enabled').onchange = e => save({background_enabled:e.target.checked});
  for (const [id, key, output, suffix] of ranges) {
    $(id).oninput = e => { preferences[key] = Number(e.target.value); $(output).value = e.target.value + suffix; applyAppearance(); };
    $(id).onchange = e => save({[key]:Number(e.target.value)});
  }
  $('background-preview').onclick = () => $('background-file').click();
  $('background-file').onchange = e => {
    const file = e.target.files[0]; if (!file) return;
    e.target.value = '';
    const message = $('background-message');
    message.dataset.state = 'error';
    if (!['image/png', 'image/jpeg', 'image/webp', 'image/gif'].includes(file.type)) { message.textContent = '图片格式不支持，请选择 PNG、JPEG、WebP 或 GIF'; return; }
    if (file.size > 20 * 1024 * 1024) { message.textContent = '图片不能超过 20 MB，请选择较小的图片'; return; }
    message.dataset.state = 'pending'; message.textContent = '正在读取图片…';
    const reader = new FileReader();
    reader.onload = () => { message.textContent = '正在保存图片…'; save({background_image:reader.result}, 'background-message'); };
    reader.onerror = () => { message.dataset.state = 'error'; message.textContent = '读取图片失败，请重试'; };
    reader.readAsDataURL(file);
  };
  loadPreference().catch(() => {});
  ctx.provide('preferences', {getSendKey:() => preferences.send_key});
}
