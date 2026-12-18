export const name = 'settings-help';
export const inject = ['settings.ui'];

export function apply(ctx) {
  const panel = document.createElement('section');
  panel.innerHTML = `<div class="settings-group"><h2>使用帮助</h2><p class="settings-note">在「模型配置」中添加服务商和主模型，然后回到首页开始对话。使用远程模型时，请求会发送到所选服务商。</p></div>
    <div class="settings-group"><h2>本机数据</h2><p class="settings-note">配置、会话和资料保存在用户目录的 .kkbot 文件夹中。关闭浏览器标签页后，已提交的任务会继续执行。</p></div>`;
  ctx.onDispose(ctx.get('settings.ui').register({id:'help', label:'帮助与反馈', panel}));
}
