export const name = 'plan-view';
export const inject = ['floating.panel'];

// Derive the display from persisted events, so a reopened session shows the same plan.
export function planSnapshot(run) {
  const events = run?.events || [];
  const createdIndex = events.findLastIndex(event => event.type === 'plan_created');
  const created = events[createdIndex];
  if (!created) return null;
  const steps = (created.steps || []).map(({id,title}) => ({id,title,status:'pending'}));
  const byId = new Map(steps.map(step => [step.id,step]));
  for (const event of events.slice(createdIndex + 1)) {
    if (event.type !== 'plan_step') continue;
    const step = byId.get(event.step_id);
    if (step) step.status = event.status;
  }
  const terminal = ['failed','cancelled','interrupted'].includes(run.status) ? run.status : null;
  if (terminal) for (const step of steps) {
    if (step.status === 'running') step.status = terminal;
  }
  return {steps, status:events.filter(event => event.type === 'plan_status').at(-1)?.status || terminal || run.status};
}

export function apply(ctx) {
  const floating = ctx.get('floating.panel');
  function attach(toolbar, host) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'plan-view-toggle';
    button.textContent = '执行计划'; button.hidden = true; button.setAttribute('aria-expanded', 'false');
    toolbar.append(button);
    const panel = floating.create({host, title:'执行计划', onClose:() => button.setAttribute('aria-expanded','false')});
    let sessionId = null, displayedRun = null;
    const autoOpened = new WeakSet();
    function open() { panel.show(); button.setAttribute('aria-expanded','true'); }
    button.onclick = () => { if (panel.visible) {panel.hide(); button.setAttribute('aria-expanded','false');} else open(); };
    function update(session) {
      if (sessionId !== session?.id) { sessionId = session?.id; displayedRun = null; panel.hide(); button.setAttribute('aria-expanded','false'); }
      const run = [...(session?.runs || [])].reverse().find(item => item.events?.some(event => event.type === 'plan_created'));
      button.hidden = !run;
      if (!run) {panel.hide(); return;}
      if (run !== displayedRun) {
        displayedRun = run;
        if (['queued','running'].includes(run.status) && !autoOpened.has(run)) {autoOpened.add(run); open();}
      }
      const snapshot = planSnapshot(run);
      const scroll = panel.content.scrollTop;
      panel.content.replaceChildren();
      const completed = snapshot.steps.filter(step => step.status === 'completed').length;
      const meta = document.createElement('div'); meta.className = 'plan-progress';
      meta.textContent = `${completed} / ${snapshot.steps.length} 步已完成`;
      const list = document.createElement('ol'); list.className = 'plan-steps';
      const labels = {pending:'等待中',running:'执行中',completed:'已完成',failed:'失败',cancelled:'已停止',interrupted:'已中断'};
      for (const [index, step] of snapshot.steps.entries()) {
        const row = document.createElement('li'); row.className = 'plan-step'; row.dataset.status = step.status;
        const marker = document.createElement('span'); marker.className = 'plan-step-marker'; marker.textContent = String(index + 1);
        const main = document.createElement('div'); main.className = 'plan-step-main';
        const line = document.createElement('div'); line.className = 'plan-step-line';
        const title = document.createElement('strong'); title.textContent = step.title;
        const state = document.createElement('span'); state.className = 'plan-step-state'; state.textContent = labels[step.status] || step.status;
        line.append(title,state); main.append(line);
        row.append(marker,main); list.append(row);
      }
      panel.content.append(meta,list); panel.content.scrollTop = scroll;
    }
    function destroy() {button.remove(); panel.destroy();}
    return {update,destroy};
  }
  ctx.provide('plan.view', {attach});
}
