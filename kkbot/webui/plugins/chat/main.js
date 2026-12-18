import {turnList} from './turn-list.js';
import {setupConfirmation} from './confirmation.js';
import {chooseProjectDirectory} from './project-picker.js';
import {startRun, resumeRun, updateRunSettings} from '../../transport.js';
import {setupComposerPickers} from './pickers.js';
import {commandMatches, setupSlashCommands, slashCommand} from './slash-commands.js';
import {MAX_FILE_REFERENCES, referenceList} from './file-references.js';
import {eventTime, runTiming, processTiming, formatDuration, terminalEvents} from './timing.js';
const MODEL_RETRY_STATUS = '模型请求失败，正在重试…';
const MODEL_WAIT_STATUS = '正在等待模型响应…';

export function buildTimeline(events) {
  const items=[], calls=new Map();
  let thinking=null, modelStart=null;
  function closeThinking(time) {
    if(thinking)thinking.end=time;
    thinking=null;
    modelStart=null;
  }
  for(const event of events){
    const time=eventTime(event);
    if(event.node==='llm'){
      closeThinking(time);
      if(event.status==='running')modelStart=time;
    }else if(event.type==='model_retry' || terminalEvents.includes(event.type)){
      closeThinking(time);
    }
    if(event.type==='model_delta' && ['thinking','content'].includes(event.kind)){
      if(event.kind==='thinking'){
        if(thinking && thinking.iteration!==event.iteration)closeThinking(time);
        if(!thinking){
          thinking={type:'thinking',iteration:event.iteration,text:'',start:modelStart ?? time};
          items.push(thinking);
        }
        thinking.text+=event.content || '';
      }else{
        closeThinking(time);
        const last=items.at(-1);
        if(last?.type==='content' && last.iteration===event.iteration)last.text+=event.content || '';
        else items.push({type:'content',iteration:event.iteration,text:event.content || ''});
      }
    }else if(event.type==='model_delta' && event.kind==='tool_call'){
      closeThinking(time);
    }else if(event.type==='tool_start'){
      closeThinking(time);
      const item={type:'tool',event,result:null,start:time};
      items.push(item);calls.set(event.call_id,item);
    }else if(event.type==='tool_result'){
      const item=calls.get(event.call_id);
      if(item){item.result=event.content;item.end=time;calls.delete(event.call_id);}
    }
  }
  const response=events.find(event=>event.type==='response');
  const live=streamingAnswer(events);
  const finalIteration=[...items].reverse().find(item=>item.type==='content')?.iteration;
  const finalItems=items.filter(item=>item.type==='content' && item.iteration===finalIteration);
  const streamed=finalItems.map(item=>item.text).join('').trim();
  // A bounded run can prepend the stop reason to the streamed summary.
  const finalText=response?.content?.trim();
  const isFinal=streamed && (finalText===streamed ||
    (['iteration_limit','repeated_tool_batch'].includes(response?.stop_reason) && finalText?.endsWith('\n\n'+streamed)));
  if(isFinal || live){
    return items.filter(item=>!finalItems.includes(item));
  }
  return items;
}

// Keep model text in the main reply and group only adjacent thinking/tool events.
export function groupTimeline(timeline) {
  const groups=[];
  for(const [index,item] of timeline.entries()){
    if(item.type==='content') groups.push({type:'content',item,index});
    else {
      let group=groups.at(-1);
      if(group?.type!=='process') groups.push(group={type:'process',index,items:[]});
      group.items.push({item,index});
    }
  }
  return groups;
}

// A provider can emit text before deciding to call a tool. Show it immediately;
// if a tool follows, the same text becomes a process message again.
export function streamingAnswer(events) {
  if(events.some(event=>terminalEvents.includes(event.type)))return null;
  let iteration=null, text='', hasTool=false, start=null;
  for(const event of events){
    if(event.type==='node' && event.node==='llm' && event.status==='running'){
      iteration=event.iteration; text=''; hasTool=false;start=null;
    }else if(event.type==='model_delta' && event.kind==='content'){
      if(iteration!==event.iteration){iteration=event.iteration;text='';hasTool=false;start=null;}
      start ??= eventTime(event);
      text+=event.content || '';
    }else if((event.type==='model_delta' && event.kind==='tool_call') || event.type==='tool_start')hasTool=true;
    else if(event.type==='model_retry'){text='';hasTool=false;start=null;}
  }
  return text && !hasTool ? {iteration,text,start} : null;
}

export function isThinkingActive(events, timeline, index, status) {
  if(index!==timeline.length-1 || timeline[index]?.type!=='thinking' || !['queued','running'].includes(status))return false;
  for(let i=events.length-1;i>=0;i--){
    const event=events[i];
    if(event.type==='node' && event.node==='llm' && ['completed','failed','cancelled'].includes(event.status))return false;
    if(event.type==='model_delta')return event.kind==='thinking';
    if(['response','error','cancelled'].includes(event.type))return false;
  }
  return false;
}

export function captureScrollPosition(element, forceFollow=false) {
  return {top:element.scrollTop, follow:forceFollow || element.scrollHeight-element.scrollTop-element.clientHeight < 32};
}

export function restoreScrollPosition(element, position) {
  element.scrollTop=position.follow ? element.scrollHeight : position.top;
}

function icon(name) {
  return '<svg class="ui-icon" aria-hidden="true"><use href="/assets/icons.svg#'+name+'"></use></svg>';
}

export const name = 'chat';
export function formatTokenCount(value) {
  const count=Number(value);
  return count<1000 ? String(count) : `${Math.round(count/100)/10}k`;
}
const compactTokens=value=>value == null ? '—' : formatTokenCount(value).toUpperCase();
const exactTokens=value=>value == null ? '未知' : String(value);

export function formatContextUsage(usage) {
  const {input_tokens: input, context_window: capacity, context_percent: reported}=usage;
  const percent=Number.isFinite(reported) ? reported
    : Number.isFinite(input) && capacity>0 ? Math.round(input/capacity*10000)/100 : null;
  const ratio=percent===null ? null : Math.max(0,Math.min(100,percent));
  const label=percent===null ? '—%' : `${percent}%`;
  return {
    text: `ctx ${compactTokens(input)} / ${compactTokens(capacity)} · ${label}`,
    detail: `最近一次主 Agent 模型调用的上下文（token）：${exactTokens(input)} / ${exactTokens(capacity)}${percent == null ? '' : `（${percent}%）`}。`,
    ratio,
  };
}
export function formatTurnUsage(events) {
  const counts=[0,0,0], reported=[0,0,0];
  let calls=0;
  for(const event of events){
    const usage=event.type==='subagent_event' ? event.event : event;
    if(usage?.type!=='model_usage')continue;
    calls++;
    const {input_tokens: input, output_tokens: output}=usage;
    const values=[input,output,usage.total_tokens ?? (input != null && output != null ? input+output : null)];
    for(const [index,value] of values.entries()){
      if(value==null)continue;
      counts[index]+=value;
      reported[index]++;
    }
  }
  const metrics=[['↓','输入'],['↑','输出'],['Σ','总计']].flatMap(([symbol,label],index)=>{
    if(!reported[index])return [];
    const partial=reported[index]<calls ? '*' : '';
    return [{text:`${symbol} ${compactTokens(counts[index])}${partial}`,detail:`${label} ${exactTokens(counts[index])}${partial}`}];
  });
  if(!metrics.length)return null;
  const detail=reported.some(count=>count>0 && count<calls) ? ' * 表示该项只累计了已有计数。' : '';
  return {
    text: metrics.map(metric=>metric.text).join(' • '),
    detail: `本轮累计用量（token）：${metrics.map(metric=>metric.detail).join('，')}。${detail}`,
  };
}
export function latestModelUsage(session) {
  for(const run of [...(session?.runs || [])].reverse()){
    const usage=[...(run.events || [])].reverse().find(event=>event.type==='model_usage' && event.scope!=='context_compaction');
    if(usage)return usage;
  }
  return null;
}
// /compact 只写压缩检查点，不会新增 model_usage 事件；后端在检查点更新后下发估算值，
// 否则指示器会一直停在上一次真实调用的数字上。
export function contextUsageView(session) {
  const reported=latestModelUsage(session);
  const estimate=session?.context_estimate;
  if(estimate?.tokens != null){
    const capacity=reported?.context_window ?? null;
    return {...formatContextUsage({input_tokens:estimate.tokens,context_window:capacity}),
      detail:`压缩后的上下文估算（token）：${exactTokens(estimate.tokens)}${capacity == null ? '' : ` / ${exactTokens(capacity)}`}，不含 system prompt 与工具 schema；下一次对话后按真实用量显示。`};
  }
  return reported ? formatContextUsage(reported) : null;
}
export const inject = ['notifications.ui', 'navigation.ui', 'dom', 'flow', 'models', 'preferences', 'sessions', 'projects', 'message.renderer', 'trajectory', 'task.artifacts', 'workbench', 'plan.view', 'kkapps.preview'];
export function apply(ctx) {
  const $ = ctx.get('dom').byId, esc=ctx.get('dom').escapeHTML;
  ctx.onDispose(setupComposerPickers([$('task-mode'), $('execution-mode')]));
  const flow=ctx.get('flow'), models=ctx.get('models'), preferences=ctx.get('preferences');
  const sessions=ctx.get('sessions'), renderer=ctx.get('message.renderer'), trajectory=ctx.get('trajectory');
  const projects=ctx.get('projects');
  const conversation=$('conversation'), history=$('chat-history');
  let viewMode='chat';
  const toolbar=document.createElement('nav');toolbar.className='conversation-toolbar';toolbar.setAttribute('aria-label','对话视图');
  const modes=document.createElement('div');modes.className='view-switch';
  const chatView=document.createElement('button'), traceView=document.createElement('button');
  chatView.type=traceView.type='button';chatView.textContent='对话';traceView.textContent='轨迹';
  function selectView(mode){viewMode=mode;if(mode==='chat')trajectory.hide();chatView.setAttribute('aria-pressed',String(mode==='chat'));traceView.setAttribute('aria-pressed',String(mode==='trace'));renderChat();}
  chatView.onclick=()=>selectView('chat');traceView.onclick=()=>selectView('trace');
  chatView.setAttribute('aria-pressed','true');traceView.setAttribute('aria-pressed','false');modes.append(chatView,traceView);toolbar.append(modes);conversation.before(toolbar);
  const artifacts=ctx.get('task.artifacts').attach(toolbar,conversation.parentElement,()=>trajectory.hide(), addReference);
  const workbench=ctx.get('workbench').attach(addReference);
  const navigation = ctx.get('navigation.ui');
  const notifications = ctx.get('notifications.ui');
  navigation?.attachChat(toolbar, () => { artifacts.close(); trajectory.hide(); });
  const preview=ctx.get('kkapps.preview').attach(artifacts);
  ctx.onDispose(preview.dispose);
  const planView=ctx.get('plan.view').attach(toolbar,conversation.parentElement);
  ctx.onDispose(()=>planView.destroy());
  let commandBusy=false, creatingProjectSession=false, current=null, chats=[], projectList=[], search='', defaultWorkdir='';
  const executions=new Map();
  const activeExecution=()=>executions.get(current?.id);
  const isActive=id=>executions.has(id) || chats.some(chat=>chat.id===id && chat.live);
  const messages=document.createElement('div');messages.className='conversation-messages';
  const collapsedProjects=new Set(), projectLimits=new Map();
  let ordinaryCollapsed=false, projectsCollapsed=false, ordinaryLimit=10, projectsLimit=10;
  let refreshVersion=0;
  let selectionVersion=0;
  const sessionKey='kkbot.chat.session';
  function rememberSession() {
    notifications?.selectSession(current?.id);
    try {
      if(current) sessionStorage.setItem(sessionKey,current.id);
      else sessionStorage.removeItem(sessionKey);
    } catch {}
  }
  const openTools=new Set(), openThinking=new WeakMap(), processState=new WeakMap(), processViews=new WeakMap();
  const searchBox=$('history-search'), searchToggle=$('history-search-toggle');
  const searchPanel=$('history-search-panel'), searchClear=$('history-search-clear');
  function updateSearch() {
    searchClear.hidden=!searchBox.value;
    const query=searchBox.value.trim();
    if(query===search)return;
    search=query;
    ordinaryLimit=10;projectsLimit=10;projectLimits.clear();
    refresh();
  }
  function toggleSearch(open) {
    searchPanel.hidden=!open;
    searchToggle.setAttribute('aria-expanded',String(open));
    if(open)searchBox.focus();
    else {
      searchBox.value='';
      updateSearch();
      searchToggle.focus();
    }
  }
  searchToggle.onclick=()=>toggleSearch(searchPanel.hidden);
  searchClear.onclick=()=>{searchBox.value='';updateSearch();searchBox.focus();};
  searchBox.oninput=event=>{if(!event.isComposing)updateSearch();};
  searchBox.oncompositionend=updateSearch;
  searchPanel.onkeydown=event=>{if(event.key==='Escape'&&!event.isComposing){event.preventDefault();toggleSearch(false);}};
  const statusRow=document.createElement('div'); statusRow.className='conversation-status';
  statusRow.setAttribute('role','status');
  const spinner=document.createElement('span'); spinner.className='conversation-status-icon';
  spinner.setAttribute('aria-hidden','true');
  const status=document.createElement('span');
  const compactProgress=document.createElement('progress');
  compactProgress.className='compact-progress';
  compactProgress.setAttribute('aria-label','会话压缩批次进度');
  compactProgress.hidden=true;
  let compactStatus=false;
  statusRow.append(spinner,status,compactProgress);
  const queue=document.createElement('div'); queue.className='pending-list'; queue.hidden=true; $('composer').before(queue);
  const composerMeta=document.createElement('div');composerMeta.className='composer-meta';
  const contextUsage=document.createElement('span');contextUsage.className='context-usage';contextUsage.hidden=true;
  const contextLabel=document.createElement('span');
  contextUsage.append(contextLabel);
  composerMeta.append(statusRow,contextUsage);
  const closeMenus=event=>{history.querySelectorAll('.history-menu[open]').forEach(menu=>{if(!menu.contains(event.target))menu.open=false;});};
  document.addEventListener('click',closeMenus);
  const stop=document.createElement('button'); stop.type='button'; stop.className='stop-run'; stop.textContent='停止'; stop.hidden=true; $('send').before(stop);
  $('composer').before(composerMeta);
  const confirmation=setupConfirmation($('composer'));
  const liveClocks=new WeakMap();
  let durationTimer=null, liveDurations=[];
  function currentTime(clock) {
    return clock.time + (performance.now() - clock.received);
  }
  function renderDuration(element, label, start, end, clock) {
    const update=()=>{
      const finish=clock ? Math.max(end ?? start,currentTime(clock)) : end ?? start;
      const value=label+formatDuration(finish-start);
      if(element.textContent!==value)element.textContent=value;
    };
    update();
    if(clock){
      liveDurations.push(update);
      durationTimer ??= setInterval(()=>liveDurations.forEach(tick=>tick()),100);
    }
  }
  function clearDurations() {
    clearInterval(durationTimer);
    durationTimer=null;
    liveDurations=[];
  }
  ctx.onDispose(()=>{clearDurations();composerMeta.remove();});
  function appendProcessDuration(summary, timing, clock) {
    if(timing.start===null)return;
    const elapsed=document.createElement('span');elapsed.className='process-duration';elapsed.setAttribute('aria-live','off');
    renderDuration(elapsed,'耗时 ',timing.start,timing.end,timing.active ? clock : null);
    summary.append(elapsed);
  }
  stop.onclick=()=>{
    const execution=activeExecution();
    if(!execution?.cancel)return;
    execution.stopping=true;
    setRunStatus(execution,'正在停止任务…');
    stop.disabled=true;
    execution.cancel();
  };
  ctx.onDispose(()=>{document.removeEventListener('click',closeMenus);toolbar.remove();queue.remove();stop.remove();confirmation.dispose();});
  function showError(error){status.textContent=error.message || String(error);}
  let historyTimer=null, disposed=false;
  ctx.onDispose(()=>{disposed=true;clearTimeout(historyTimer);});
  async function refresh(){
    const version=++refreshVersion;
    clearTimeout(historyTimer);
    try{
      const [nextChats,nextProjects]=await Promise.all([sessions.list(search),projects.list()]);
      if(disposed || version!==refreshVersion)return;
      chats=nextChats;projectList=nextProjects;renderHistory();
      if(chats.some(chat=>chat.live && !executions.has(chat.id))) historyTimer=setTimeout(refresh,3000);
    }catch(error){if(!disposed && version===refreshVersion)showError(error);}
  }
  function showSession(session){
    if(current?.id!==session?.id)clearReferences();
    current=session;
    rememberSession();
    compactStatus=false;
    const execution=activeExecution();
    status.textContent=execution?.message || '';
    stop.hidden=!execution;
    stop.disabled=!!execution?.stopping;
    confirmation.hide();
    flow.hide();
    if(execution){
      showRunInteraction(execution);
      syncRunControls(execution);
    }else{
      const lastRun=session?.runs.at(-1);
      if(lastRun){
        const settings={task_mode:lastRun.task_mode || 'general',execution_mode:lastRun.execution_mode || 'ask'};
        for(const event of lastRun.events){
          if(['queued','started','run_settings_changed'].includes(event.type))readRunControls(settings,event);
        }
        syncModes(settings);
      }else{
        syncModes({task_mode:'code',execution_mode:'auto'});
      }
    }
    updateQueue();
  }
  async function openSession(id) {
    if(uploading || commandBusy)return;
    const version=++selectionVersion;
    try {
      const existing=executions.get(id);
      const session=existing?.session ?? await sessions.get(id);
      if(disposed || version!==selectionVersion || uploading || commandBusy)return;
      showSession(executions.get(id)?.session ?? session);
      const lastRun=current.runs.findLast(run=>!run.page_context?.resource && !run.events[0]?.page_resource);
      const project=projectList.find(p=>p.id===current.project_id);
      const previous=lastRun?.workdir;
      const roots=[defaultWorkdir,project?.path,...projectList.map(p=>p.path)].filter(Boolean);
      const available=previous && (!defaultWorkdir || roots.some(root=>previous===root || previous.startsWith(root+'/')));
      setWorkdir(available ? previous : project?.path || defaultWorkdir);
      if(!activeExecution())followLiveRun(current,[]);
      renderChat({follow:true});
      renderHistory();
    }catch(error){if(version===selectionVersion)showError(error);}
  }
  function projectSessionsActive(id){
    return chats.some(chat=>chat.project_id===id && isActive(chat.id)) ||
      [...executions.values()].some(execution=>execution.session.project_id===id);
  }
  function renderHistory(){
    history.replaceChildren();
    function sessionRow(chat){
      const row=document.createElement('div'); row.className='history-row'+(chat.id===current?.id?' selected':'');
      const select=document.createElement('button'); select.className='history-item'; select.textContent=chat.title; select.title=chat.title;
      select.onclick=()=>openSession(chat.id);
      const hint=notifications?.sessionHint(chat.id);
      if(hint){
        const marker=document.createElement('span');marker.className='history-notice';
        marker.title=hint;marker.setAttribute('aria-hidden','true');
        select.setAttribute('aria-description',hint);
        row.append(select,marker);
      }else if(isActive(chat.id)){
        const indicator=document.createElement('span');indicator.className='history-running';
        indicator.title='任务进行中';indicator.setAttribute('aria-hidden','true');
        select.setAttribute('aria-label',chat.title+'，任务进行中');
        row.append(select,indicator);
      }else row.append(select);
      const menu=document.createElement('details'); menu.className='history-menu';
      const more=document.createElement('summary');more.innerHTML=icon('ellipsis');more.setAttribute('aria-label','会话操作 '+chat.title);more.title='会话操作';
      const actions=document.createElement('div');actions.className='history-actions';
      const rename=document.createElement('button'); rename.type='button'; rename.textContent='重命名'; rename.setAttribute('aria-label','重命名会话 '+chat.title);
      rename.onclick=async()=>{if(isActive(chat.id))return;const title=prompt('输入会话名称',chat.title);if(title===null)return;try{await sessions.rename(chat.id,title);await refresh();}catch(e){showError(e);}};
      const remove=document.createElement('button'); remove.type='button'; remove.textContent='删除'; remove.setAttribute('aria-label','删除会话 '+chat.title);
      remove.onclick=async()=>{if(isActive(chat.id) || commandBusy || !confirm('确定删除此会话及其记录？'))return;try{await sessions.delete(chat.id);if(current?.id===chat.id)newChat();await refresh();}catch(e){showError(e);}};
      actions.append(rename,remove);menu.append(more,actions);row.append(menu);return row;
    }
    function sectionToggle(label, expanded, toggle){
      const button=document.createElement('button');button.type='button';button.className='history-section-toggle';
      button.innerHTML=icon('chevron-right');button.append(label);button.setAttribute('aria-expanded',String(expanded));button.onclick=toggle;return button;
    }
    function showMore(container, remaining, action){
      if(remaining<=0)return;
      const button=document.createElement('button');button.type='button';button.className='history-more';button.textContent='查看更多';button.setAttribute('aria-label',`查看更多（剩余 ${remaining} 项）`);button.onclick=action;container.append(button);
    }
    const ordinary=document.createElement('div');ordinary.className='history-section-title';
    ordinary.append(sectionToggle('普通会话',!ordinaryCollapsed,()=>{ordinaryCollapsed=!ordinaryCollapsed;renderHistory();}));history.append(ordinary);
    const normal=chats.filter(chat=>!chat.project_id);
    if(!ordinaryCollapsed){
      for(const chat of normal.slice(0,ordinaryLimit))history.append(sessionRow(chat));
      showMore(history,normal.length-ordinaryLimit,()=>{ordinaryLimit+=10;renderHistory();});
      if(!normal.length){const empty=document.createElement('p');empty.className='history-empty';empty.textContent=search?'没有匹配的对话':'暂无对话';history.append(empty);}
    }
    const heading=document.createElement('div');heading.className='history-section-title project-heading';
    heading.append(sectionToggle('项目',!projectsCollapsed,()=>{projectsCollapsed=!projectsCollapsed;renderHistory();}));
    const add=document.createElement('button');add.type='button';add.className='project-action';add.innerHTML=icon('plus');add.title='添加项目';add.setAttribute('aria-label','添加项目');
    add.onclick=async()=>{try{const path=await chooseProjectDirectory(projects);if(!path)return;await projects.add(path);projectsCollapsed=false;await refresh();}catch(e){showError(e);}};
    heading.append(add);history.append(heading);
    let visibleProjects=projectList, matchingProjects=new Set();
    if(search){
      matchingProjects=new Set(chats.map(chat=>chat.project_id).filter(Boolean));
      visibleProjects=[...projectList].sort((a,b)=>Number(matchingProjects.has(b.id))-Number(matchingProjects.has(a.id)));
    }
    if(search&&!projectsCollapsed&&!matchingProjects.size){
      const empty=document.createElement('p');empty.className='history-empty';empty.textContent='无匹配会话';history.append(empty);
    }
    if(!projectsCollapsed) for(const project of visibleProjects.slice(0,projectsLimit)){
      const header=document.createElement('div');header.className='project-row';
      const toggle=document.createElement('button');toggle.className='project-toggle';toggle.title=project.path;toggle.innerHTML=icon('chevron-right')+icon('folder');const name=document.createElement('span');name.textContent=project.name;toggle.append(name);toggle.setAttribute('aria-expanded',String(!collapsedProjects.has(project.id)));
      toggle.onclick=()=>{collapsedProjects.has(project.id)?collapsedProjects.delete(project.id):collapsedProjects.add(project.id);renderHistory();};
      const create=document.createElement('button');create.className='project-action';create.dataset.openChat='';create.innerHTML=icon('plus');create.title='在项目中新建会话';create.setAttribute('aria-label','在 '+project.name+' 中新建会话');
      create.onclick=async()=>{if(uploading||commandBusy||creatingProjectSession)return;creatingProjectSession=true;const version=++selectionVersion;try{const session=await sessions.create(project.id);if(uploading||commandBusy||version!==selectionVersion)return;showSession(executions.get(session.id)?.session ?? session);collapsedProjects.delete(project.id);setWorkdir(project.path);renderChat();await refresh();$('prompt').focus();}catch(e){showError(e);}finally{creatingProjectSession=false;}};
      const menu=document.createElement('details');menu.className='history-menu project-menu';
      const more=document.createElement('summary');more.innerHTML=icon('ellipsis');more.title='项目设置';more.setAttribute('aria-label','项目设置 '+project.name);
      const actions=document.createElement('div');actions.className='history-actions';
      const remove=document.createElement('button');remove.type='button';remove.textContent='移除项目';remove.setAttribute('aria-label','移除项目 '+project.name);
      remove.onclick=async()=>{if(projectSessionsActive(project.id)||!confirm('移除项目？项目目录不会删除，会话将移到普通会话。'))return;try{await projects.delete(project.id);if(current?.project_id===project.id){current.project_id=null;setWorkdir(defaultWorkdir);}await refresh();}catch(e){showError(e);}};
      actions.append(remove);menu.append(more,actions);header.append(toggle,create,menu);history.append(header);
      if(!collapsedProjects.has(project.id)){const group=document.createElement('div');group.className='project-sessions';const items=chats.filter(c=>c.project_id===project.id), limit=projectLimits.get(project.id) || 10;for(const chat of items.slice(0,limit))group.append(sessionRow(chat));showMore(group,items.length-limit,()=>{projectLimits.set(project.id,limit+10);renderHistory();});history.append(group);}
    }
    if(!projectsCollapsed)showMore(history,visibleProjects.length-projectsLimit,()=>{projectsLimit+=10;renderHistory();});
  }
  const turns=turnList(conversation,messages,()=>renderChat(),run=>{
    const views=processViews.get(run), states=processState.get(run);
    if(views && states)for(const [key,previous] of views){
      const state=states.get(key);
      if(state){
        state.scrollTop=previous.scrollTop;
        state.follow=previous.scrollHeight-previous.scrollTop-previous.clientHeight < 32;
      }
    }
    processViews.delete(run);
  });
  ctx.onDispose(turns.dispose);
  let replyExtension;
  ctx.provide('chat.replies', {
    attach(extension) {
      replyExtension=extension;
      turns.forEach(turn=>turn.refreshReply?.());
      return ()=>{
        if(replyExtension!==extension)return;
        replyExtension=null;
        turns.forEach(turn=>turn.refreshReply?.());
      };
    },
  });
  function renderChat({follow=false}={}){
    liveDurations=[];
    artifacts.update(current);
    planView.update(current);
    const usage=contextUsageView(current);
    contextUsage.hidden=!usage;
    if(usage){
      const {text,detail,ratio}=usage;
      contextLabel.textContent=text;
      contextUsage.title=detail;
      contextUsage.style.setProperty('--context-used',`${ratio ?? 0}%`);
      if(ratio===null){
        for(const attr of ['role','aria-label','aria-valuenow','aria-valuetext'])contextUsage.removeAttribute(attr);
      }else{
        contextUsage.setAttribute('role','meter');
        contextUsage.setAttribute('aria-label','上下文窗口占用');
        contextUsage.setAttribute('aria-valuenow',String(ratio));
        contextUsage.setAttribute('aria-valuetext',detail);
      }
    }
    const conversationPosition=captureScrollPosition(conversation,follow);
    const processing=Boolean(activeExecution()) || commandBusy;
    const statusClass=processing ? 'conversation-status is-processing' : 'conversation-status';
    if(statusRow.className!==statusClass)statusRow.className=statusClass;
    if(viewMode==='trace'){
      trajectory.render(conversation,current,()=>{
        artifacts.close();
      });
      restoreScrollPosition(conversation,conversationPosition);
      if(!liveDurations.length)clearDurations();
      return;
    }
    const runs=current?.runs || [];
    if(messages.parentNode!==conversation)conversation.replaceChildren(messages);
    const restoreProcesses=[];
    turns.update(runs,conversationPosition.follow,processing,run=>{
      const turn={};
      const user=document.createElement('article');user.className='message user';
      const bubble=document.createElement('div');bubble.className='bubble';
      bubble.textContent=run.prompt;
      if(run.file_references?.length) bubble.append(referenceList(run.file_references));
      user.append(bubble);
      const reply=document.createElement('article');reply.className='message assistant';
      reply.innerHTML='<div class="answer"><div class="reply-content"></div></div>';
      const body=reply.querySelector('.reply-content');
      turn.nodes=[user,reply];
      const timeline=buildTimeline(run.events), response=run.events.find(event=>event.type==='response'), liveAnswer=streamingAnswer(run.events);
      const groups=groupTimeline(timeline);
      const {start,end}=runTiming(run), clock=run.status==='running' ? liveClocks.get(run) : null;
      const states=processState.get(run) || new Map(), views=new Map();
      processState.set(run,states);processViews.set(run,views);
      for(const [groupIndex,group] of groups.entries()){
        if(group.type==='content'){
          const content=document.createElement('div');content.className='final-answer';content.innerHTML=renderer.render(group.item.text);
          content.querySelectorAll('.copy').forEach(b=>b.onclick=()=>navigator.clipboard?.writeText(b.closest('.code').querySelector('code').textContent));
          body.append(content);continue;
        }
        const state=states.get(group.index) || {open:null,scrollTop:0,follow:true};states.set(group.index,state);
        const active=groupIndex===groups.length-1 && !response && !liveAnswer && ['queued','running'].includes(run.status);
        const process=document.createElement('details');process.className='run-process';
        process.open=state.open ?? active;
        const summary=document.createElement('summary');
        summary.innerHTML=icon('chevron-right');
        summary.append(run.status==='failed'?'查看未完成的执行过程':'思考与执行过程');
        appendProcessDuration(summary,processTiming(group,end,Boolean(clock)),clock);
        if(response)summary.insertAdjacentHTML('beforeend','<span class="process-completed" role="img" aria-label="已完成">'+icon('check')+'</span>');
        summary.onclick=()=>{state.open=!process.open;};
        const scroller=document.createElement('div');scroller.className='run-process-scroll';
        scroller.setAttribute('tabindex','0');scroller.setAttribute('aria-label','思考与工具执行过程');
        process.append(summary,scroller);body.append(process);
        const populate=()=>{
          if(!process.open || views.has(group.index))return;
          views.set(group.index,scroller);
          const thinkingPreviews=[];
          const expanded=openThinking.get(run) || new Set();openThinking.set(run,expanded);
          for(const {index,item} of group.items){
            if(item.type==='thinking'){
              const details=document.createElement('details');details.className='process-thinking';details.open=expanded.has(index);
              const summary=document.createElement('summary');
              const label=document.createElement('span');label.className='thinking-label';label.textContent='思考';
              const preview=document.createElement('span');preview.className='thinking-preview';preview.textContent=item.text.replace(/\s+/g,' ').trim();
              const active=item.end===undefined && isThinkingActive(run.events,timeline,index,run.status);
              summary.append(label,preview);
              summary.onclick=()=>details.open?expanded.delete(index):expanded.add(index);
              const content=document.createElement('div');content.className='process-content thinking-content';
              const showThinking=()=>{if(details.open && !content.hasChildNodes())content.innerHTML=renderer.render(item.text);};
              details.ontoggle=showThinking;
              if(details.open)showThinking();
              details.append(summary,content);scroller.append(details);thinkingPreviews.push({preview,active});
            }else if(item.type==='tool'){
              const event=item.event, row=document.createElement('div');row.className='process-tool';
              let args;try{args=JSON.parse(event.arguments);}catch{args={command:event.arguments};}
              row.innerHTML='<details class="tool"><summary><span class="tool-name">'+esc(event.tool)+'</span><code class="tool-command">'+esc(args.command || event.arguments || '')+'</code><span class="tool-status">执行中</span></summary><div><strong>参数</strong><pre>'+esc(event.arguments || '')+'</pre><div class="tool-output"></div></div></details>';
              const details=row.querySelector('details'), key=(run.id || current.id)+':'+event.call_id;
              details.open=openTools.has(key);details.querySelector('summary').onclick=()=>details.open?openTools.delete(key):openTools.add(key);
              if(item.result!==null){
                const result=item.result, failed=result?.error || (typeof result?.exit_code==='number' && result.exit_code!==0);
                row.querySelector('.tool-status').textContent=failed?'执行失败':'已完成';
                const output=row.querySelector('.tool-output');
                const showOutput=()=>{
                  if(!details.open || output.hasChildNodes())return;
                  const pre=document.createElement('pre');
                  pre.textContent=typeof result==='string'?result:JSON.stringify(result,null,2);
                  output.innerHTML='<strong>执行结果</strong>';
                  output.append(pre);
                };
                details.ontoggle=showOutput;
                if(details.open)showOutput();
              }
              scroller.append(row);
            }
          }
          const restore=()=>{
            for(const {preview,active} of thinkingPreviews)if(active)preview.scrollLeft=preview.scrollWidth;
            scroller.scrollTop=state.follow?scroller.scrollHeight:state.scrollTop;
          };
          return restore;
        };
        process.ontoggle=()=>populate()?.();
        if(process.open)restoreProcesses.push(populate());
      }
      if(response || liveAnswer){
        const answer=document.createElement('div');answer.className='final-answer';
        turn.refreshReply=()=>{
          const origin=run.events[0]?.page_resource;
          const extra=response && replyExtension?.(origin, response.content);
          if(turn.rendered && !turn.extended && !extra)return;
          turn.rendered=true;
          turn.extended=!!extra;
          if(response)artifacts.renderDelivery(answer,run,extra?.summary ?? response.content);
          else answer.innerHTML=renderer.render(liveAnswer.text);
          answer.querySelectorAll('.copy').forEach(b=>b.onclick=()=>navigator.clipboard?.writeText(b.closest('.code').querySelector('code').textContent));
          if(extra?.actions)answer.append(extra.actions);
        };
        turn.refreshReply();
        body.append(answer);
        if(liveAnswer && run.awaitingModel){
          const process=document.createElement('details');process.className='run-process';process.open=true;
          const summary=document.createElement('summary');summary.innerHTML=icon('chevron-right');summary.append('思考与执行过程');
          appendProcessDuration(summary,{start:liveAnswer.start,end,active:true},clock);
          const scroller=document.createElement('div');scroller.className='run-process-scroll';
          const waiting=document.createElement('div');waiting.className='process-content';waiting.textContent='模型仍在生成，请稍候…';
          scroller.append(waiting);process.append(summary,scroller);body.append(process);
        }
      }
      if(['failed','cancelled','interrupted'].includes(run.status)){
        const row=document.createElement('div');row.className='run-error';
        const error=[...run.events].reverse().find(e=>e.type==='error');row.textContent=run.status==='failed'?'任务失败：'+(error?.message || '未知错误'):run.status==='cancelled'?'任务已停止':'任务因服务重启中断';
        const trace=document.createElement('button');trace.textContent='查看轨迹';trace.onclick=()=>trajectory.open(run);row.append(trace);
        const retry=document.createElement('button');retry.textContent='重试';retry.disabled=processing;turn.retry=retry;retry.onclick=async()=>{
          const session=current;
          const workspace_context=workbench.context?.(run.workdir);
          let page_context;
          try { page_context=await navigation?.pageContext(run.workdir); }
          catch(error){showError(error);return;}
          if(current!==session || activeExecution())return;
          runTurn({
            prompt:run.prompt,model_id:run.model_id,workdir:run.workdir,execution_mode:run.execution_mode,
            task_mode:run.task_mode,
            file_references:run.file_references, workspace_context, page_context,
            reasoning_effort:run.reasoning_effort ?? run.events.find(event=>event.reasoning_effort)?.reasoning_effort,
          });
        };row.append(retry);body.append(row);
      }
      const usage=formatTurnUsage(run.events);
      if(start!==null || response || usage){
        const footer=document.createElement('footer');footer.className='turn-metrics';
        const summary=document.createElement('div');summary.className='turn-summary';
        if(typeof response?.content==='string' && response.content.trim()){
          const copy=document.createElement('button');copy.type='button';copy.className='turn-copy';
          copy.innerHTML=icon('copy');copy.title='复制最终回复';
          copy.setAttribute('aria-label',copy.title);
          copy.onclick=async()=>{
            try{
              await navigator.clipboard.writeText(response.content);
              copy.innerHTML=icon('check');
              copy.title='已复制';
            }catch{
              copy.innerHTML=icon('x');
              copy.title='复制失败';
            }
            copy.setAttribute('aria-label',copy.title);
          };
          summary.append(copy);
        }
        if(start!==null){
          const duration=document.createElement('span');duration.className='turn-duration';
          duration.setAttribute('aria-live','off');
          renderDuration(duration,'任务耗时 ',start,end,clock);
          summary.append(duration);
        }
        if(summary.children.length)footer.append(summary);
        if(usage){
          const tokenUsage=document.createElement('span');tokenUsage.className='turn-token-usage';
          tokenUsage.textContent=usage.text;tokenUsage.title=usage.detail;
          footer.append(tokenUsage);
        }
        if(footer.children.length)body.append(footer);
      }
      return turn;
    });
    if(!runs.length){
      clearDurations();
      messages.innerHTML='<div class="welcome"><h1>Hey，你来啦！</h1><p>今天想一起做点什么？</p></div>';
      return;
    }
    for(const restore of restoreProcesses)restore();
    restoreScrollPosition(conversation,conversationPosition);
    if(!liveDurations.length)clearDurations();
  }
  function updateQueue(){
    const pending=activeExecution()?.pending ?? [];
    queue.replaceChildren();queue.hidden=!pending.length;
    pending.forEach((task,i)=>{const row=document.createElement('div');const label=document.createElement('span');label.textContent='等待发送：'+task.prompt;const remove=document.createElement('button');remove.type='button';remove.textContent='移除';remove.onclick=()=>{pending.splice(i,1);updateQueue();};row.append(label,remove);queue.append(row);});
    $('send').disabled=uploading || commandBusy || pending.length>=16;
  }
  function newChat(){
    if(uploading||commandBusy)return;
    selectionVersion++;
    showSession(null);
    if(defaultWorkdir)setWorkdir(defaultWorkdir);
    renderChat();renderHistory();$('prompt').focus();
  }
  $('new-chat').onclick=newChat;
  const promptInput=$('prompt'), fileInput=$('attachment-input'), previews=$('attachment-previews');
  const referenceDraft=document.createElement('div');
  referenceDraft.className='file-reference-draft';
  referenceDraft.hidden=true;
  promptInput.before(referenceDraft);
  let attachments=[], references=[], uploading=false;
  function renderReferences(){
    referenceDraft.hidden=!references.length;
    referenceDraft.replaceChildren(referenceList(references,reference=>{
      references=references.filter(item=>item!==reference);
      renderReferences();
      promptInput.focus();
    }));
  }
  function clearReferences(){
    references=[];
    renderReferences();
  }
  function addReference(reference){
    if(uploading){showError(new Error('请等待附件上传完成后再添加引用'));return false;}
    if(references.some(item=>JSON.stringify(item)===JSON.stringify(reference))){
      promptInput.focus();
      return true;
    }
    if(references.length>=MAX_FILE_REFERENCES){showError(new Error('每条消息最多引用 5 段文件内容'));return false;}
    references.push(reference);
    renderReferences();
    if(viewMode!=='chat')selectView('chat');
    promptInput.focus();
    return true;
  }
  ctx.provide('chat.references', {add: addReference});
  const resizePrompt=()=>{promptInput.style.height='auto';promptInput.style.height=Math.min(promptInput.scrollHeight, 200)+'px';};
  const renderAttachments=()=>{
    previews.replaceChildren();previews.hidden=!attachments.length;
    attachments.forEach(item=>{
      const card=document.createElement('div');card.className='attachment-card';card.title=item.file.name;
      if(item.url){const img=document.createElement('img');img.src=item.url;img.alt='';card.append(img);}
      else{const icon=document.createElement('span');icon.className='attachment-file-icon';icon.textContent='▤';icon.setAttribute('aria-hidden','true');card.append(icon);}
      const label=document.createElement('span');label.className='attachment-name';label.textContent=item.file.name;
      const remove=document.createElement('button');remove.type='button';remove.className='attachment-remove';remove.textContent='×';remove.setAttribute('aria-label','移除附件 '+item.file.name);
      remove.onclick=()=>{attachments=attachments.filter(entry=>entry!==item);if(item.url)URL.revokeObjectURL(item.url);renderAttachments();};
      card.append(label,remove);previews.append(card);
    });
  };
  function addAttachments(files){
    for(const file of files){
      if(file.size>20*1024*1024){showError(new Error('附件 '+file.name+' 超过 20 MB，请选择较小的文件'));continue;}
      if(attachments.length>=10){showError(new Error('一次最多添加 10 个附件'));break;}
      attachments.push({file,url:file.type.startsWith('image/')?URL.createObjectURL(file):null});
    }
    renderAttachments();
  }
  $('attach-button').onclick=()=>fileInput.click();
  fileInput.onchange=()=>{addAttachments(fileInput.files);fileInput.value='';};
  promptInput.addEventListener('paste',event=>{const files=Array.from(event.clipboardData?.items || []).filter(item=>item.kind==='file').map(item=>item.getAsFile()).filter(Boolean);if(files.length){if(!event.clipboardData?.getData('text/plain'))event.preventDefault();addAttachments(files);}});
  promptInput.addEventListener('input',resizePrompt);
  ctx.onDispose(()=>{referenceDraft.remove();for(const item of attachments)if(item.url)URL.revokeObjectURL(item.url);});
  const commandMenu=setupSlashCommands(promptInput, name=>{
    promptInput.value='/'+name;
    resizePrompt();
    executeCommand(name);
  });
  ctx.onDispose(commandMenu.dispose);
  function interceptCommand(value) {
    const command=slashCommand(value);
    if(command){
      if(command.hasArguments)status.textContent=`请单独输入 /${command.name}，该命令无需参数`;
      else executeCommand(command.name);
      return true;
    }
    if(!commandMatches(value).length)return false;
    status.textContent='请选择菜单里的完整命令';
    return true;
  }
  function updateCompactProgress(event) {
    if(event.phase==='preparing')status.textContent='正在读取会话历史…';
    else if(event.phase==='summarizing'){
      compactProgress.max=event.total;
      compactProgress.value=event.completed;
      status.textContent=event.completed===event.total
        ? `已完成 ${event.completed}/${event.total} 批，正在检查摘要…`
        : `正在压缩第 ${event.completed+1}/${event.total} 批 · 已完成 ${event.completed} 批`;
    }else if(event.phase==='retrying'){
      status.textContent=`第 ${event.completed+1}/${event.total} 批摘要达到输出上限，正在重试…`;
    }else if(event.phase==='saving')status.textContent='正在保存摘要…';
  }
  async function executeCommand(name) {
    commandMenu.close();
    if(commandBusy || uploading)return;
    if((name!=='new' && activeExecution()) || creatingProjectSession){status.textContent='请等待当前会话操作完成后再运行命令';return;}
    if(name==='clear' && current && !confirm('清空当前会话的消息和计划记录？此操作无法撤销。'))return;
    const draft=promptInput.value;
    const fromDraft=slashCommand(draft)?.name===name;
    if(fromDraft){
      promptInput.value='';
      resizePrompt();
    }
    selectionVersion++;
    commandBusy=true;
    compactStatus=name==='compact';
    compactProgress.hidden=!compactStatus;
    compactProgress.removeAttribute('value');
    promptInput.disabled=true;
    updateQueue();
    status.textContent=name==='compact'?'正在压缩会话上下文…':name==='clear'?'正在清空会话…':'正在新建会话…';
    renderChat();
    try {
      const result=await sessions.command(name,current?.id ?? null,$('model-select').value || null,
        compactStatus ? updateCompactProgress : undefined);
      if(result.session){
        showSession(result.session);
        if(name==='new'){
          clearReferences();
          if(current.project_id)collapsedProjects.delete(current.project_id);
          if(current.project_id)projectsCollapsed=false;
          else ordinaryCollapsed=false;
        }
        openTools.clear();
        flow.hide();
        selectView('chat');
        await refresh();
      }
      if(result.context_estimate && current)current.context_estimate=result.context_estimate;
      if(result.before_tokens != null){
        status.textContent=`${result.message}，估算 ${formatTokenCount(result.before_tokens)} → ${formatTokenCount(result.after_tokens)} tokens`;
      }else status.textContent=result.message || '已新建会话';
    }catch(error){
      if(fromDraft)promptInput.value=draft;
      showError(error);
    }
    finally{
      commandBusy=false;
      compactProgress.hidden=true;
      promptInput.disabled=false;
      updateQueue();
      resizePrompt();
      renderChat();
      if(!promptInput.closest('[hidden]'))promptInput.focus();
    }
  }
  function submitTask(prompt, options){
    commandMenu.close();promptInput.value='';resizePrompt();
    clearReferences();
    const task={prompt,...options};
    const execution=activeExecution();
    if(execution){execution.pending.push(task);updateQueue();}else runTurn(task);
  }
  function runOptions(){
    return {model_id:$('model-select').value||null,workdir:$('workdir').value.trim(),
      execution_mode:$('execution-mode').value,reasoning_effort:models.reasoningEffort?.(),
      task_mode:$('task-mode').value};
  }
  ctx.provide('chat.runOptions', runOptions);
  $('composer').onsubmit=e=>{
    e.preventDefault();const prompt=promptInput.value.trim();if(commandBusy||uploading)return;
    if(interceptCommand(prompt))return;
    if((!prompt&&!attachments.length&&!references.length)||(activeExecution()?.pending.length ?? 0)>=16)return;
    const options={...runOptions(), file_references:references.length ? [...references] : undefined};
    options.page_context=navigation?.pageContext(options.workdir);
    options.workspace_context=workbench.context?.(options.workdir);
    if(!attachments.length&&!options.page_context?.then){submitTask(prompt || '请解释这些引用。',options);return;}
    const selected=[...attachments];uploading=true;$('send').disabled=true;promptInput.disabled=true;fileInput.disabled=true;$('attach-button').disabled=true;previews.inert=referenceDraft.inert=true;status.textContent=selected.length?'正在上传附件…':'正在读取应用背景…';
    (async()=>{
      options.page_context = await options.page_context;
      if (!selected.length) {
        status.textContent='';
        submitTask(prompt || '请解释这些引用。', options);
        return;
      }
      const uploaded=[];
      for(const item of selected){
        if(!item.uploaded){const data=new FormData();data.append('file',item.file);const response=await fetch('/api/attachments',{method:'POST',body:data});const result=await response.json();if(!response.ok)throw new Error(result.error || '附件上传失败');item.uploaded=result;}
        uploaded.push(item.uploaded);
      }
      let notice='';
      if(selected.some(item=>item.file.type.startsWith('image/') || /\.(png|jpe?g|gif|webp)$/i.test(item.file.name))){
        const response=await fetch('/api/profiles');const profiles=await response.json();
        if(!response.ok)throw new Error(profiles.error || '无法读取模型配置');
        const id=options.model_id || profiles.active_profile;
        if(profiles.profiles.find(profile=>profile.id===id)?.vision !== true) notice='\n\n提示：当前模型未启用图片输入，图片仅作为文件提供给工具，模型无法直接看到图片。';
      }
      const text=(prompt || '请处理这些附件。')+notice+'\n\n附件文件路径：\n'+uploaded.map(item=>'- '+item.path).join('\n');
      for(const item of selected){if(item.url)URL.revokeObjectURL(item.url);}
      attachments=attachments.filter(item=>!selected.includes(item));renderAttachments();submitTask(text,options);
    })().catch(showError).finally(()=>{uploading=false;promptInput.disabled=false;fileInput.disabled=false;$('attach-button').disabled=false;previews.inert=referenceDraft.inert=false;updateQueue();});
  };
  function runTurn(task, session=current, pending=null){
    if(!pending && (commandBusy || interceptCommand(task.prompt)))return;
    if(!session){
      session={id:crypto.randomUUID(),runs:[]};
      current=session;
    }
    if(current===session){
      compactStatus=false;
      if(!pending)selectionVersion++;
      rememberSession();
    }
    const previous=session.runs.flatMap(run=>{const answer=run.events.find(e=>e.type==='response');return answer?[{role:'user',content:run.prompt},{role:'assistant',content:answer.content}]:[];}).slice(-24);
    const run={...task,status:'queued',events:[]};
    session.runs.push(run);
    followRun(session,run,pending ?? [],onEvent=>startRun(task.prompt,previous,onEvent,session.id,{
      model_id:task.model_id,workdir:task.workdir,execution_mode:task.execution_mode || 'ask',
      reasoning_effort:task.reasoning_effort,
      task_mode:task.task_mode || 'general',
      file_references:task.file_references, workspace_context:task.workspace_context, page_context:task.page_context,
    }));
  }
  function followLiveRun(session,pending){
    const run=session.runs.find(item=>item.live && ['queued','running'].includes(item.status));
    if(!run)return false;
    const cursor=run.events.at(-1)?.event_seq ?? 0;
    followRun(session,run,pending,onEvent=>resumeRun(session.id,run.id,cursor,onEvent));
    return true;
  }
  function setRunStatus(execution,message){
    execution.message=execution.stopping ? '正在停止任务…' : message;
    if(current===execution.session && !commandBusy && status.textContent!==execution.message)status.textContent=execution.message;
  }
  const controlFields=['model_id','reasoning_effort','execution_mode','task_mode'];
  let syncingRunControls=false;
  function readRunControls(run,event){
    for(const key of controlFields)if(Object.hasOwn(event,key))run[key]=event[key];
  }
  function syncModes(settings){
    for(const field of ['execution_mode','task_mode']){
      const mode=$(field.replace('_','-'));
      if(settings[field] && mode.value!==settings[field]){
        mode.value=settings[field];
        mode.dispatchEvent(new Event('change',{bubbles:true}));
      }
    }
  }
  function syncRunControls(execution){
    const settings={...execution.run,...execution.selection};
    syncingRunControls=true;
    try{
      syncModes(settings);
      models.setRunSelection?.(settings.model_id,settings.reasoning_effort);
    }finally{syncingRunControls=false;}
  }
  function changeRunControls(changes){
    const execution=activeExecution();
    if(syncingRunControls || !execution || execution.stopping)return;
    if(updateRunSettings(execution.run.id,changes))execution.selection={...execution.selection,...changes};
  }
  const changeModel=event=>changeRunControls(event.detail);
  const changeTask=()=>changeRunControls({task_mode:$('task-mode').value});
  const changeMode=()=>changeRunControls({execution_mode:$('execution-mode').value});
  $('model-select').addEventListener('run-settings-change',changeModel);
  $('task-mode').addEventListener('change',changeTask);
  $('execution-mode').addEventListener('change',changeMode);
  ctx.onDispose(()=>{
    $('model-select').removeEventListener('run-settings-change',changeModel);
    $('task-mode').removeEventListener('change',changeTask);
    $('execution-mode').removeEventListener('change',changeMode);
  });
  function showRunInteraction(execution){
    flow.start();
    for(const event of execution.run.events)if(event.node)flow.event({...event,type:'node'});
    syncRunConfirmation(execution);
  }
  function syncRunConfirmation(execution){
    const request=execution.waiting.values().next().value;
    if(request)confirmation.show(request);
    else confirmation.hide();
  }
  function followRun(session,run,pending,connect){
    let modelWaitTimer=null, renderPending=false;
    const waiting=new Map();
    for(const event of run.events){
      if(['queued','started','run_settings_changed'].includes(event.type))readRunControls(run,event);
      if(['user_question','approval_request'].includes(event.type))waiting.set(event.request_id,{...event,run_id:run.id});
      else if(['user_question_resolved','approval_resolved'].includes(event.type))waiting.delete(event.request_id);
    }
    const execution={session,run,pending,waiting,stopping:false,cancel:null,message:''};
    executions.set(session.id,execution);
    setRunStatus(execution,run.id?'正在同步任务…':'等待执行…');
    const recent=eventTime(run.events.at(-1));
    if(recent!==null)liveClocks.set(run,{time:Math.max(recent,Date.now()),received:performance.now()});
    if(current===session){
      stop.hidden=false;stop.disabled=false;
      showRunInteraction(execution);
      syncRunControls(execution);
      updateQueue();
      renderChat({follow:true});
    }
    renderHistory();
    execution.cancel=connect(event=>{
      if(disposed)return;
      const visible=current===session;
      if(event.type==='app_preview_cancel'){
        preview.cancel(event.request_id);
        return;
      }
      if(event.type==='app_preview_request'){
        preview.run(event, () => current === session);
        return;
      }
      if(event.type==='reconnecting'){
        preview.cancelRun(run.id);
        setRunStatus(execution,'连接已断开，正在重连…');
        return;
      }
      if(event.type==='attached'){
        run.status=event.status;
        const request=waiting.values().next().value;
        setRunStatus(execution,request?.type==='user_question'?'等待你的回答…':request?'等待授权…':run.status==='queued'?'等待执行…':'正在处理任务…');
        if(visible){confirmation.reconnected(run.id);renderChat();}
        return;
      }
      if(event.type==='approval_error' || event.type==='user_answer_error'){
        if(visible)confirmation.error(event);
        return;
      }
      if(event.type==='run_settings_error'){
        execution.selection=null;
        if(visible)syncRunControls(execution);
        setRunStatus(execution,event.message || '任务设置更新失败');
        return;
      }
      if(['queued','started','run_settings_changed'].includes(event.type)){
        readRunControls(run,event);
        if(execution.selection &&
          Object.entries(execution.selection).every(([key,value])=>run[key]===value))execution.selection=null;
        if(visible && !execution.selection)syncRunControls(execution);
      }
      const clock=liveClocks.get(run);
      event.timestamp ??= new Date(clock ? currentTime(clock) : Date.now()).toISOString();
      const time=eventTime(event);
      if(time!==null)liveClocks.set(run,{time,received:performance.now()});
      const previous=run.events.at(-1);
      const continued=event.type==='model_delta' && ['thinking','content'].includes(event.kind) &&
        previous?.type===event.type && previous.kind===event.kind && previous.iteration===event.iteration &&
        previous.step_id===event.step_id && previous.scope===event.scope;
      if(continued){
        previous.content=(previous.content || '')+(event.content || '');
        previous.event_seq=event.event_seq;
      }else run.events.push(event);
      if(event.run_id)run.id=event.run_id;
      if(visible)flow.event(event);
      if(modelWaitTimer!==null){clearTimeout(modelWaitTimer);modelWaitTimer=null;}
      run.awaitingModel=false;
      if(event.type==='model_delta' && event.kind==='content'){
        modelWaitTimer=setTimeout(()=>{
          modelWaitTimer=null;
          if(run.status==='running' && streamingAnswer(run.events)){
            run.awaitingModel=true;
            if(!disposed && current===session)renderChat();
          }
        },1500);
      }
      if(event.type==='workspace_files' && visible){
        workbench.filesChanged?.(event);
        navigation?.filesChanged(event);
        const reveal=event.files.length && !run.events[0]?.page_resource && !conversation.parentElement?.matches('.page-only');
        artifacts.update(session,true,reveal ? run.id : undefined);
      }
      if(event.type==='queued')setRunStatus(execution,`排队中，前面还有 ${event.ahead} 个任务`);
      else if(event.type==='started'){run.status='running';setRunStatus(execution,'正在处理任务…');}
      else if(event.node==='llm' && event.status==='running')setRunStatus(execution,MODEL_WAIT_STATUS);
      else if(event.type==='run_settings_changed' && ![MODEL_WAIT_STATUS,MODEL_RETRY_STATUS].includes(execution.message))setRunStatus(execution,'任务设置已更新');
      else if(event.type==='plan_status')setRunStatus(execution,event.status==='planning'?'正在制定计划…':event.status==='resuming'?'正在恢复计划…':event.status==='replanning'?'正在根据已有成果重新规划…':event.status==='summarizing'?'正在汇总结果…':'正在处理任务…');
      else if(event.type==='model_retry')setRunStatus(execution,MODEL_RETRY_STATUS);
      else if(event.type==='tool_loop_detected')setRunStatus(execution,'检测到工具重复执行，正在处理已有结果…');
      else if(['user_question','approval_request','user_question_resolved','approval_resolved'].includes(event.type)){
        if(event.type==='user_question' || event.type==='approval_request')waiting.set(event.request_id,event);
        else waiting.delete(event.request_id);
        const request=waiting.values().next().value;
        setRunStatus(execution,request?.type==='user_question'?'等待你的回答…':request?'等待授权…':'正在处理任务…');
        if(visible)syncRunConfirmation(execution);
      }
      else if(event.type==='model_delta' && event.kind==='content' && !continued && !streamingAnswer(run.events.slice(0,-1))){
        for(const state of processState.get(run)?.values() || [])state.open=false;
      }
      else if(terminalEvents.includes(event.type)){
        preview.cancelRun(run.id);
        if(event.type==='response'){for(const state of processState.get(run)?.values() || [])state.open=false;}
        run.status={response:'completed',error:'failed',cancelled:'cancelled',interrupted:'interrupted'}[event.type];
        run.live=false;
        executions.delete(session.id);
        if(visible){
          confirmation.hide();stop.hidden=true;
          if(!commandBusy)status.textContent={response:'任务已完成',error:'任务执行失败',cancelled:'任务已停止',interrupted:'任务因服务重启中断'}[event.type];
        }
        if(!followLiveRun(session,pending)){
          if(pending.length)runTurn(pending.shift(),session,pending);
          else if(visible)updateQueue();
        }
        refresh();
      }
      if([MODEL_WAIT_STATUS,MODEL_RETRY_STATUS].includes(execution.message) && ['model_delta','model_usage'].includes(event.type)){
        setRunStatus(execution,'正在处理任务…');
      }
      if((event.type==='started' || event.type==='queued') && !chats.some(chat=>chat.id===session.id))refresh();
      if(!visible)return;
      if(event.type==='model_delta'){
        if(!renderPending){
          renderPending=true;
          requestAnimationFrame(()=>{
            renderPending=false;
            if(!disposed && current===session)renderChat();
          });
        }
      }else renderChat();
    });
    run.id ||= execution.cancel.runId;
  }
  $('prompt').addEventListener('keydown',e=>{
    if(e.defaultPrevented || e.key!=='Enter' || e.isComposing)return;
    const shortcut=!e.shiftKey && !e.altKey && slashCommand(promptInput.value);
    const send=preferences.getSendKey()==='enter' ? !e.shiftKey&&!e.ctrlKey&&!e.metaKey : e.ctrlKey||e.metaKey;
    if(shortcut || send){e.preventDefault();$('composer').requestSubmit();}
  });
  models.load().then(()=>{const execution=activeExecution();if(execution)syncRunControls(execution);})
    .catch(error=>{$('model-select').innerHTML='<option value="">模型加载失败</option>';showError(error);});
  const workdir = $('workdir');
  const showWorkdir = () => {
    workdir.title=workdir.value || '选择或输入 workspace 路径';
    $('workdir-label').textContent=workdir.value.split(/[\\/]/).filter(Boolean).at(-1) || workdir.value || '工作目录';
  };
  function setWorkdir(path) {
    workdir.value=path;
    showWorkdir();
    syncWorkbench();
  }
  function syncWorkbench() {
    const path = workdir.value.trim();
    workbench.setWorkdir(path);
    navigation?.workdirChanged(path);
  }
  workdir.addEventListener('input',showWorkdir);
  workdir.addEventListener('change',syncWorkbench);
  ctx.onDispose(()=>workdir.removeEventListener('change',syncWorkbench));
  fetch('/api/workspace').then(r=>{if(!r.ok)throw new Error('读取工作路径失败');return r.json();}).then(data=>{defaultWorkdir=data.workspace;if(!current)setWorkdir(data.workspace);for(const path of [data.workspace,...data.directories])$('workspace-list').append(new Option(path));}).catch(showError);
  if(notifications)ctx.onDispose(notifications.subscribe('home',renderHistory));
  let savedSession;
  try { savedSession=sessionStorage.getItem(sessionKey); } catch {}
  if(savedSession){
    renderChat();renderHistory();refresh();openSession(savedSession);
  }else {newChat();refresh();}
}
