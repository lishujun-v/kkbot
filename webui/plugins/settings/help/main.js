export const name = 'settings-help';
export const inject = ['settings.ui'];

export function apply(ctx) {
  const panel = document.createElement('section');
  panel.innerHTML = `<header class="settings-page-head"><h1>帮助与反馈</h1><p>使用中遇到问题时，可以查看项目中的使用说明。</p></header>
    <div class="settings-group"><h2>使用帮助</h2><p class="settings-note">请查阅项目目录中的 README.md，了解启动、配置和使用方法。</p></div>
    <div class="settings-group"><h2>反馈问题</h2><p class="settings-note">目前尚未配置反馈渠道。</p></div>`;
  ctx.onDispose(ctx.get('settings.ui').register({id:'help', label:'帮助与反馈', panel}));
}
