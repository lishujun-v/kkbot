export const name = 'flow';
export const inject = ['dom'];
const MODEL_RETRY_STATUS = '模型服务暂时不可用，正在重试…';

export function apply(ctx) {
  const $ = ctx.get('dom').byId;
  const panel = $('flow'), toggle = $('toggle-flow');
  function open() {
    panel.hidden = false;
    panel.classList.remove('collapsed');
    toggle.textContent = '收起 ⌃';
  }
  function hide() { panel.hidden = true; }
  toggle.onclick = () => {
    const collapsed = panel.classList.toggle('collapsed');
    toggle.textContent = collapsed ? '展开 ⌄' : '收起 ⌃';
  };
  ctx.onDispose(() => { toggle.onclick = null; });
  ctx.provide('flow', {
    open, hide,
    start() {
      document.querySelectorAll('#flow .node').forEach(n => n.className = 'node' + (n.classList.contains('single') ? ' single' : ''));
      $('flow-status').textContent = '执行中'; $('flow-detail').textContent = '正在准备任务…';
    },
    event(event) {
      if (event.type === 'node') {
        const node = [...panel.querySelectorAll('[data-node]')].find(n => n.dataset.node === event.node);
        if (node) { node.classList.remove('running', 'completed'); if (['running', 'completed'].includes(event.status)) node.classList.add(event.status); }
        $('flow-detail').textContent = event.status === 'running' ? '正在处理 ' + (node?.textContent || '任务') + '…' : '正在处理任务…';
      } else if (event.type === 'model_retry') $('flow-detail').textContent = MODEL_RETRY_STATUS;
      else if (['model_delta', 'model_usage'].includes(event.type) && $('flow-detail').textContent === MODEL_RETRY_STATUS) {
        $('flow-detail').textContent = '正在处理任务…';
      }
      else if (event.type === 'response') {
        const stopStatus = {iteration_limit:'已达轮数上限', repeated_tool_batch:'已停止重复调用'}[event.stop_reason];
        $('flow-status').textContent = stopStatus || '已完成';
        $('flow-detail').textContent = stopStatus ? '已汇总当前进展' : '任务执行完成';
      } else if (event.type === 'error') { $('flow-status').textContent = '执行失败'; $('flow-detail').textContent = event.message; }
    },
  });
}
