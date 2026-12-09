const base = '/api/discussions';

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('无法连接讨论服务');
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error || '讨论操作失败'), {status: response.status});
  return data;
}

function post(path, value) {
  return request(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)});
}

export const discussions = {
  list: () => request(base).then(data => data.discussions),
  get: id => request(base + '/' + encodeURIComponent(id)),
  generate: payload => post(base + '/roles', payload).then(data => data.roles),
  create: payload => post(base, payload),
  resume: id => post(base + '/' + encodeURIComponent(id) + '/resume', {}),
  upload: file => {
    const body = new FormData();
    body.append('file', file);
    return request('/api/attachments', {method: 'POST', body});
  },
};
