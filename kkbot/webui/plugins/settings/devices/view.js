export const permissionGroups = [
  ['文件与工作目录', [
    ['directory', '浏览工作目录', '查看默认工作目录的文件名、大小和子目录。'],
    ['files', '传输附件和交付物', '上传附件，并下载自己任务回复中的交付文件。'],
    ['workspace_read', '读取工作目录文件', '在手机上轻点预览、长按保存普通文件。需要同时开启上面两项权限。'],
  ]],
  ['任务执行', [
    ['approval', '审批自己的任务', '发起询问模式任务，并审批其中的命令。'],
    ['auto_run', '使用自动模式', '自动模式下，工具执行无需逐次审批。'],
    ['tasks', '查看电脑任务', '查看所有来源的任务状态和提示词摘要。'],
    ['run_options', '选择模型和工作模式', '查看可用主模型，选择通用、调研或代码模式。'],
    ['workspaces', '选择工作空间', '在默认工作空间内选择子目录执行任务。'],
    ['schedules', '管理定时任务', '查看、创建、修改、删除和执行电脑上的定时任务。'],
  ]],
  ['知识库', [
    ['knowledge_import', '保存手机笔记', '把手机确认的文字或链接保存到知识库收件箱。'],
    ['knowledge', '检索知识库', '查看各项目的客观知识和关联条目。'],
  ]],
];

export const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/assets/icons.svg#${name}"></use></svg>`;
const link = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 13.5l4-4m-6 1-2.5 2.5a3.9 3.9 0 0 0 5.5 5.5l2.5-2.5m2.5-2.5 2.5-2.5A3.9 3.9 0 0 0 13 5.5L10.5 8"/></svg>';
const phone = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="2.5" width="12" height="19" rx="2.5"/><path d="M10 18.5h4M10 5h4"/></svg>';

export const deviceRow = `
  <span class="device-icon">${phone}</span>
  <div class="device-info"><div class="device-row-title"><strong data-name></strong><span class="device-status" data-online></span></div>
    <p class="device-muted" data-seen></p><p class="device-muted" data-read-status hidden></p></div>
  <button type="button" class="settings-secondary device-action" aria-haspopup="dialog">管理权限 ${icon('chevron-right')}</button>`;

export const template = `
  <section class="device-connection" aria-labelledby="device-connection-title">
    <div class="device-connection-main">
      <span class="device-icon">${link}</span>
      <div class="device-connection-info">
        <div class="device-row-title"><h2 id="device-connection-title">设备连接</h2><span class="device-status" data-status></span></div>
        <p class="device-muted" data-summary>正在读取设备互联状态…</p>
      </div>
      <button type="button" class="settings-save device-action" data-primary aria-haspopup="dialog" hidden>${icon('plus')} <span></span></button>
    </div>
    <div class="device-connection-foot" data-connection-foot hidden>
      <span class="device-route">${link}<span data-route></span></span>
      <button type="button" class="device-quiet device-action" data-configure aria-haspopup="dialog">连接设置 ${icon('chevron-right')}</button>
    </div>
  </section>
  <p class="device-warning" data-network-warning hidden></p>
  <p class="device-warning" data-status-error role="status" hidden></p>
  <section class="device-list-section" aria-labelledby="device-list-title" hidden>
    <div class="device-list-head"><h2 id="device-list-title">已配对设备</h2><span class="device-muted" data-count></span></div>
    <ul class="device-list"></ul>
    <div class="device-empty" data-empty hidden><strong>暂无已配对设备</strong><p class="device-muted" data-empty-help></p></div>
  </section>
  <p class="device-feedback" data-feedback role="status" hidden></p>

  <dialog class="device-dialog" aria-labelledby="device-dialog-title">
    <header><h2 id="device-dialog-title"></h2>
      <button type="button" class="device-quiet device-close" aria-label="关闭面板" autofocus>${icon('x')}</button>
    </header>
    <div class="device-dialog-body">
      <section data-view="connection" hidden>
        <div data-connected hidden>
          <p><strong data-active-route></strong></p>
          <p class="device-muted" data-active-backup hidden></p>
          <p class="device-muted" data-remote hidden></p>
          <p class="device-muted">关闭互联后可以切换连接方式。重启 KKBot 后会自动恢复互联。手动关闭后，下次启动仍保持关闭。</p>
          <div class="device-actions"><button type="button" class="settings-secondary device-danger" data-disable>关闭互联</button></div>
        </div>
        <form data-enable-form hidden>
          <label class="device-field">连接方式<select data-host></select></label>
          <p class="device-muted" data-host-help></p>
          <label class="device-field" data-backup-row hidden>备用 Wi-Fi<select data-backup></select></label>
          <p class="device-muted" data-backup-help hidden>USB 断开时，手机可通过同一个可信 Wi-Fi 尝试重新连接。</p>
          <div class="device-actions"><button type="submit" class="settings-save" data-enable>开启互联</button></div>
        </form>
      </section>
      <section data-view="pair" hidden>
        <div class="device-pair" data-scan>
          <img width="184" height="184" alt="手机配对二维码" hidden>
          <div><strong data-scan-title>打开 KKBot 手机端扫码</strong><p class="device-muted" data-scan-help></p><p class="device-muted" data-scan-time></p></div>
        </div>
        <div data-offer hidden>
          <p><strong data-pair-name></strong></p>
          <p class="device-muted">请核对手机上显示的数字。</p>
          <p class="device-code" data-code></p>
          <p class="device-muted" data-offer-time></p>
          <p class="device-muted">配对后，这台手机可以在独立会话中使用默认模型发起安全模式任务，会消耗模型额度。</p>
          <label class="device-check"><input type="checkbox" data-stop checked>允许停止自己的任务</label>
        </div>
        <div class="device-actions">
          <button type="button" class="settings-secondary" data-invite>重新生成</button>
          <button type="button" class="settings-secondary" data-deny hidden>拒绝</button>
          <button type="button" class="settings-save" data-approve hidden>数字一致，允许配对</button>
        </div>
      </section>
      <section data-view="permissions" hidden>
        <p class="device-meta" data-device-meta></p>
        <p class="device-muted" data-device-rights></p>
        <div data-permissions></div>
        <div class="device-actions"><button type="button" class="settings-secondary device-danger" data-revoke>解除配对</button></div>
      </section>
      <section data-view="confirm" hidden>
        <p class="device-meta" data-confirm-name></p>
        <p class="device-muted" data-confirm-text></p>
        <div class="device-actions">
          <button type="button" class="settings-secondary" data-back>返回</button>
          <button type="button" data-confirm></button>
        </div>
      </section>
      <p class="device-warning" data-error role="alert" hidden></p>
    </div>
  </dialog>`;
