export const name = 'session';
export const inject = [];

const progressFormat = 'application/x-ndjson';

async function readCommandProgress(body, onProgress) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) throw new Error('压缩连接提前结束，未收到完成状态');
      pending += value;
      const lines = pending.split('\n');
      pending = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === 'progress') onProgress?.(event);
        else if (event.type === 'result') return event;
        else if (event.type === 'error') throw new Error(event.error || '压缩失败');
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export function apply(ctx) {
  async function request(path, options) {
    const response = await fetch('/api/sessions' + path, options);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '会话操作失败');
    return result;
  }
  ctx.provide('sessions', {
    list: query => request('?q=' + encodeURIComponent(query || '')).then(data => data.sessions),
    get: id => request('/' + encodeURIComponent(id) + '?view=chat'),
    rename: (id, title) => request('/' + encodeURIComponent(id), {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({title})}),
    delete: id => request('/' + encodeURIComponent(id), {method:'DELETE'}),
    create: project_id => request('', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({project_id})}),
    async command(name, session_id, model_id, onProgress) {
      const response = await fetch('/api/session-commands/' + encodeURIComponent(name), {
        method: 'POST', headers: {'Content-Type': 'application/json',
          Accept: onProgress ? progressFormat : 'application/json'},
        body: JSON.stringify({session_id, model_id}),
      });
      if (response.ok && response.headers.get('Content-Type')?.startsWith(progressFormat)) {
        return readCommandProgress(response.body, onProgress);
      }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || '会话命令执行失败');
      return result;
    },
  });
  async function projectsRequest(path='', options) {
    const response=await fetch('/api/projects'+path,options), result=await response.json();
    if(!response.ok) throw new Error(result.error || '项目操作失败');
    return result;
  }
  ctx.provide('projects', {
    list:()=>projectsRequest().then(data=>data.projects),
    browse:async (path,showHidden=false)=>{const query=new URLSearchParams();if(path)query.set('path',path);if(showHidden)query.set('show_hidden','true');const response=await fetch('/api/directories'+(query.size?'?'+query:''));const data=await response.json();if(!response.ok)throw new Error(data.error || '无法打开目录');return data;},
    createDirectory:async (path,name)=>{const response=await fetch('/api/directories',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path,name})});const data=await response.json();if(!response.ok)throw new Error(data.error || '无法创建文件夹');return data;},
    add:path=>projectsRequest('',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path})}),
    delete:id=>projectsRequest('/'+encodeURIComponent(id),{method:'DELETE'}),
  });
}
