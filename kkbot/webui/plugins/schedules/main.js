import {element, icon} from '../workbench/dom.js';

export const name = 'schedules';
export const inject = ['navigation.ui', 'notifications.ui'];

const formatTime = new Intl.DateTimeFormat('zh-CN', {dateStyle: 'medium', timeStyle: 'short'});

export function apply(ctx) {
  const panel = element('section', 'rail-page schedules-page');
  panel.setAttribute('aria-label', '定时任务');
  const header = element('header', 'rail-page-heading');
  const refresh = element('button', 'rail-page-action');
  refresh.type = 'button';
  refresh.innerHTML = icon('refresh-cw');
  refresh.append('刷新');
  const body = element('div', 'schedule-body');
  const status = element('p', 'schedule-status');
  status.setAttribute('role', 'status');
  const list = element('ul', 'schedule-list');
  header.append(status, refresh);
  body.append(list);
  panel.append(header, body);
  let request, jobs = [];

  async function load() {
    request?.abort();
    const {signal} = (request = new AbortController());
    status.textContent = '正在加载定时任务…';
    try {
      const response = await fetch('/api/schedules', {signal, cache: 'no-store'});
      if (!response.ok) throw new Error();
      const {schedules} = await response.json();
      if (signal.aborted) return;
      jobs = schedules;
      list.replaceChildren(...schedules.map(job => {
        const row = element('li', 'schedule-row');
        const content = element('div');
        const time = new Date(job.next_at * 1000);
        const timing = job.enabled ? '下次运行 ' + formatTime.format(time) : '已结束';
        const interval = job.interval_seconds ? ' · 每 ' + job.interval_seconds + ' 秒' : ' · 单次';
        content.append(element('strong', '', job.prompt), element('p', '', timing + interval));
        if (job.finished_at) {
          const result = {response: '完成', error: '失败', cancelled: '取消', interrupted: '中断'}[job.last_result];
          content.append(element('p', '', '最近执行' + result + ' · ' + formatTime.format(job.finished_at * 1000)));
        }
        if (job.last_error) content.append(element('p', 'schedule-error', job.last_error));
        row.append(content);
        return row;
      }));
      status.textContent = schedules.length
        ? `共 ${jobs.length} 项 · ${jobs.filter(job => job.enabled).length} 项已启用` : '暂无定时任务。';
    } catch {
      if (!signal.aborted) status.textContent = '定时任务加载失败，请刷新重试。';
    }
  }

  refresh.onclick = load;
  ctx.onDispose(ctx.get('notifications.ui').subscribe('schedules', () => {
    if (!panel.hidden) load();
  }));
  ctx.onDispose(ctx.get('navigation.ui').register({
    id: 'schedules', panel,
    context: () => ({total: jobs.length, schedules: jobs.slice(0, 30).map(
      ({id, prompt, enabled, next_at, interval_seconds, last_error}) =>
        ({id, prompt, enabled, next_at, interval_seconds, last_error}))}),
    enter: load,
    leave: () => request?.abort(),
  }));
}
