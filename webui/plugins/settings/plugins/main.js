export const name = 'settings-plugins';
export const inject = ['dom', 'settings.ui', 'inspection.ui'];
export function apply(ctx) {
  const $ = ctx.get('dom').byId, escapeHTML = ctx.get('dom').escapeHTML;
  const panel = document.createElement('section');
  panel.innerHTML = `<header class="settings-page-head"><h1>插件管理</h1><p>查看内置能力，管理已登记的外部插件。</p></header>
    <div class="settings-list-head"><div><h2>内置插件</h2><p>内核所需的插件由 kkbot 管理。</p></div><button type="button" id="settings-plugin-graph" class="settings-secondary">查看依赖图</button></div><div id="builtin-plugins" class="settings-plugin-list"></div>
    <div class="settings-list-head"><div><h2>外部插件</h2><p>用 kkbot plugin add 安装后，可在此启用或关闭。</p></div><button type="button" id="settings-plugin-refresh" class="settings-secondary">刷新</button></div><div id="external-plugins" class="settings-plugin-list"></div><p id="plugin-message" class="settings-note" role="status"></p>`;
  async function refresh() {
    try {
      const [graphResponse, managementResponse] = await Promise.all([fetch('/api/plugins', {cache:'no-store'}), fetch('/api/plugin-management', {cache:'no-store'})]);
      if (!graphResponse.ok || !managementResponse.ok) throw new Error('加载失败，请检查服务连接。');
      const graph = (await graphResponse.json()).graph.plugins, managed = (await managementResponse.json()).plugins;
      const external = managed.filter(p => !p.builtin);
      const builtin = graph.filter(p => !external.some(e => e.entry === p.id));
      $('builtin-plugins').innerHTML = builtin.map(p => `<div class="settings-plugin-row"><div><strong>${escapeHTML(p.name)}</strong><small>${escapeHTML(p.id)}</small></div><span class="settings-plugin-status">${escapeHTML(p.status)}</span></div>`).join('') || '暂无内置插件';
      $('external-plugins').innerHTML = external.map(p => `<div class="settings-plugin-row"><div><strong>${escapeHTML(p.name)}</strong><small>${escapeHTML(p.entry)}</small></div><button type="button" class="settings-secondary plugin-toggle" data-name="${escapeHTML(p.name)}" data-enabled="${p.enabled}">${p.enabled ? '关闭' : '启用'}</button></div>`).join('') || '<p class="settings-note">暂无外部插件。</p>';
      for (const button of panel.querySelectorAll('.plugin-toggle')) button.onclick = async () => {
        button.disabled = true;
        try { const response = await fetch('/api/plugin-management/'+encodeURIComponent(button.dataset.name), {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:button.dataset.enabled !== 'true'})}); const data=await response.json(); if (!response.ok) throw new Error(data.error || '操作失败'); $('plugin-message').textContent='插件状态已更新'; await refresh(); } catch(error) { $('plugin-message').textContent=error.message; button.disabled=false; }
      };
    } catch (error) { $('plugin-message').textContent=error.message; }
  }
  ctx.onDispose(ctx.get('settings.ui').register({id:'plugins', label:'插件管理', panel, onOpen:refresh}));
  $('settings-plugin-refresh').onclick = refresh;
  $('settings-plugin-graph').onclick = () => { ctx.get('settings.ui').close(); ctx.get('inspection.ui').open(); };
}
