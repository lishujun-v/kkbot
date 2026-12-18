import assert from 'node:assert/strict';
import {resolveDeliveryPath, workspaceFiles} from '../../kkbot/webui/plugins/artifacts/main.js';

const first = {type:'workspace_files',workdir:'/work',files:[
  {path:'deleted.txt',change:'added'},{path:'report.md',change:'added'}
]};
const second = {type:'workspace_files',workdir:'/work',files:[
  {path:'report.md',change:'modified'},{path:'deleted.txt',change:'deleted'}
],incomplete:true};
const elsewhere = {type:'workspace_files',workdir:'/elsewhere',files:[{path:'report.md',change:'added'}]};
assert.deepEqual(workspaceFiles(null), {files:[], incomplete:false});
const {files, incomplete} = workspaceFiles({runs:[
  {id:'first',events:[first]},{id:'second',events:[second]},{id:'elsewhere',events:[elsewhere]}
]});
assert.equal(incomplete, true);
assert.deepEqual(files.map(({path,change,runId})=>[path,change,runId]), [
  ['report.md','added','elsewhere'],['deleted.txt','deleted','second'],['report.md','modified','second']
]);

const deliveries = [{path:'文档/库乐队 教程.md',workdir:'/work'}];
for (const path of [deliveries[0].path, './'+deliveries[0].path, '/work/'+deliveries[0].path, encodeURI(deliveries[0].path)]) {
  assert.equal(resolveDeliveryPath(deliveries, path, true), deliveries[0].path);
}
for (const path of ['库乐队 教程.md', '/elsewhere/'+deliveries[0].path, '../'+deliveries[0].path, '%invalid']) {
  assert.equal(resolveDeliveryPath(deliveries, path, true), undefined);
}
