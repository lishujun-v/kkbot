export const name = 'trajectory';
export const inject = ['dom'];

const eventKinds = {
  trace_context: 'context', trace_assistant: 'assistant', model_delta: 'assistant',
  response: 'assistant', tool_start: 'tool_call', tool_result: 'tool_result',
  code_workflow_selected: 'workflow', code_command_evidence: 'tool_result',
  model_retry: 'tool_call', error: 'error', cancelled: 'error',
};

// Project the persisted event stream without including model thinking deltas.
export function projectRun(run) {
  const events=run.events || [], snapshot=events.find(event=>event.type==='trace_context');
  const rows=[{kind:'system', content:snapshot ? (typeof snapshot.context==='string' ? snapshot.system : '旧记录未区分基础提示词与上下文，以下为完整 system 消息：\n\n'+snapshot.system) : '此历史任务未记录系统提示词'},
    {kind:'user',content:run.prompt || ''},
    {kind:'context',notice:!(snapshot && typeof snapshot.context==='string' && snapshot.context.trim()),content:snapshot && typeof snapshot.context==='string' ? (snapshot.context.trim() ? snapshot.context : '本次没有拼入额外的上下文文本') : '此任务未单独记录上下文文本'}];
  let streamed=new Map();
  const evidence=new Map(events.filter(event=>event.type==='code_command_evidence' && !event.inherited)
    .map(event=>[event.call_id,event]));
  for(const event of events){
    if(event.type==='model_delta' && event.kind==='content'){
      let row=streamed.get(event.iteration);
      if(!row){row={kind:'assistant',content:''};rows.push(row);streamed.set(event.iteration,row);}
      row.content+=event.content || '';
    }else if(event.type==='trace_assistant'){
      const row=streamed.get(event.iteration);
      if(row) row.content=event.content; else {rows.push({kind:'assistant',content:event.content});streamed.set(event.iteration,rows.at(-1));}
    }else if(event.type==='tool_start'){
      rows.push({kind:'tool_call',detail:event.tool,content:event.arguments || ''});
    }else if(event.type==='tool_result'){
      const record=evidence.get(event.call_id);
      const content=typeof event.content==='string'?event.content:JSON.stringify(event.content,null,2);
      const detail=record && record.exit_code!=null ? event.tool+' · 退出码 '+record.exit_code : event.tool;
      const command=record ? '命令 '+record.command+(record.step_id ? '\n计划步骤 '+record.step_id : '')+'\n\n' : '';
      rows.push({kind:'tool_result',detail,content:command+content});
    }else if(event.type==='code_workflow_selected'){
      rows.push({kind:'workflow',detail:event.title || event.name,content:event.summary || event.name});
    }else if(event.type==='response'){
      const last=rows.at(-1);
      if(last?.kind!=='assistant' || last.content!==event.content) rows.push({kind:'assistant',content:event.content || ''});
    }
  }
  return rows;
}
export function apply(ctx) {
  const escape = ctx.get('dom').escapeHTML;
  const dialog = document.createElement('dialog');
  dialog.className='trajectory-dialog';
  dialog.innerHTML='<header><div><h2>执行轨迹</h2><p>按时间查看本次任务记录</p></div><button type="button" aria-label="关闭">×</button></header><div class="trajectory-list"></div>';
  document.body.append(dialog); dialog.querySelector('button').onclick=()=>dialog.close();
  ctx.onDispose(()=>dialog.remove());
  let panel=null, selected=null, sessionId=null;
  function hidePanel(){
    selected=null;
    if(panel){panel.hidden=true;panel.parentElement?.classList.remove('trace-panel-open');panel.parentElement?.querySelectorAll('.trace-row').forEach(button=>button.setAttribute('aria-pressed','false'));}
  }
  function ensurePanel(container){
    if(panel)return;
    panel=document.createElement('aside');panel.className='trace-detail-panel';panel.hidden=true;
    panel.setAttribute('aria-label','轨迹详情');
    const header=document.createElement('header'), title=document.createElement('strong'), close=document.createElement('button');
    title.className='trace-detail-title';close.type='button';close.className='trace-detail-close';close.setAttribute('aria-label','关闭轨迹详情');close.textContent='×';close.onclick=hidePanel;
    const content=document.createElement('pre');content.className='trace-detail-content';
    header.append(title,close);panel.append(header,content);container.parentElement.append(panel);
  }
  function showPanel(container,row,key){
    ensurePanel(container);const changed=selected!==key;selected=key;panel.hidden=false;panel.parentElement.classList.add('trace-panel-open');
    const title=panel.querySelector('.trace-detail-title');
    title.dataset.traceKind=row.kind;
    title.textContent=row.kind+(row.detail ? ' · '+row.detail : '');
    const content=panel.querySelector('.trace-detail-content'), text=String(row.content || '（无内容）');
    content.classList.toggle('trace-notice',Boolean(row.notice));
    if(content.textContent!==text){const top=changed ? 0 : content.scrollTop;content.textContent=text;content.scrollTop=top;}
  }
  ctx.onDispose(()=>panel?.remove());
  ctx.provide('trajectory', {render(container, session, onDetail) {
    if(sessionId!==session?.id){hidePanel();sessionId=session?.id;}
    container.replaceChildren();
    const runs=session?.runs || [];
    if(!runs.length){container.innerHTML='<div class="trace-empty"><strong>暂无执行轨迹</strong><p>发送一条消息后，任务的上下文与执行过程会显示在这里。</p></div>';return;}
    const ledger=document.createElement('div');ledger.className='trace-ledger';
    runs.forEach((run,runIndex)=>{
      const section=document.createElement('section');section.className='trace-turn';
      const heading=document.createElement('div');heading.className='trace-turn-heading';heading.textContent=`任务 ${runIndex+1}`;section.append(heading);
      projectRun(run).forEach((row,index)=>{
        const key=runIndex+':'+index;
        const summary=document.createElement('button');summary.type='button';summary.className='trace-row trace-'+row.kind;
        summary.setAttribute('aria-label','查看 '+row.kind+' 详情');summary.setAttribute('aria-pressed',String(selected===key));
        summary.onclick=()=>{onDetail?.();showPanel(container,row,key);ledger.querySelectorAll('.trace-row').forEach(button=>button.setAttribute('aria-pressed',String(button===summary)));};
        const label=document.createElement('span');label.className='trace-kind';label.dataset.traceKind=row.kind;label.textContent=row.kind;
        const preview=document.createElement('span');preview.className='trace-preview'+(row.notice?' trace-notice':'');preview.textContent=(row.detail ? row.detail+' · ' : '')+String(row.content || '').replace(/\s+/g,' ').trim();
        summary.append(label,preview);
        section.append(summary);
        if(selected===key)showPanel(container,row,key);
      });ledger.append(section);
    });container.append(ledger);
  },hide:hidePanel,open(run) {
    const list=dialog.querySelector('.trajectory-list');
    const labels={started:'开始执行', queued:'排队中', tool_start:'工具调用', tool_result:'工具结果', model_delta:'模型输出', response:'任务完成', error:'执行失败', cancelled:'已停止', model_retry:'模型重试', code_workflow_selected:'代码工作流', code_command_evidence:'命令执行记录', node:'执行阶段'};
    list.innerHTML=(run.events || []).map(event=>`<details><summary><time>${escape(event.timestamp ? new Date(event.timestamp).toLocaleTimeString() : '')}</time><strong data-trace-kind="${escape(Object.hasOwn(eventKinds, event.type) ? eventKinds[event.type] : 'system')}">${escape(labels[event.type] || event.type || '执行阶段')}</strong><span>${escape(event.tool || event.node || event.status || '')}</span></summary><pre>${escape(JSON.stringify(event, null, 2))}</pre></details>`).join('') || '<p>暂无轨迹记录</p>';
    dialog.showModal();
  }});
}
