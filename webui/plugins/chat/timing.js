export const terminalEvents = ['response', 'error', 'cancelled', 'interrupted'];

export function eventTime(event) {
  const time = Date.parse(event?.timestamp);
  return Number.isFinite(time) ? time : null;
}

export function runTiming(run) {
  if (!run) return {start:null, end:null};
  const start = eventTime(run.events.find(event => event.type === 'started'));
  const last = eventTime(run.events.at(-1));
  const terminal = run.events.find(event => terminalEvents.includes(event.type));
  // After a restart, the last recorded activity is the only known endpoint.
  const end = eventTime(terminal) ??
    (run.status === 'interrupted' ? last : eventTime({timestamp:run.ended}) ?? last);
  return {start, end};
}

export function processTiming(group, fallbackEnd, running) {
  let start = null, end = null, active = false;
  for (const {item} of group.items) {
    if (item.start == null) continue;
    start = start == null ? item.start : Math.min(start, item.start);
    if (running && item.end === undefined) active = true;
    const itemEnd = item.end ?? (item.end === undefined ? fallbackEnd : item.start);
    end = Math.max(end ?? item.start, itemEnd ?? item.start);
  }
  // Wall time between the first start and last end also handles parallel tools.
  return {start, end, active};
}

export function formatDuration(milliseconds) {
  const tenths = Math.floor(Math.max(0, milliseconds) / 100);
  const seconds = Math.floor(tenths / 10);
  if (seconds < 60) return `${(tenths / 10).toFixed(1)} 秒`;
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return minutes < 60 ? `${minutes} 分 ${remainder} 秒`
    : `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分 ${remainder} 秒`;
}
