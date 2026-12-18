import assert from 'node:assert/strict';
import {apply} from '../../kkbot/webui/plugins/chat/main.js';
class Element {
  dispatchEvent(){}
  constructor(){this.children=[];this.selectors=new Map();this.value='';this.style={};this.className='';this.textContent='';this.options=[];this.selectedOptions=[];this.dataset={};}
  before(){} after(){} append(...nodes){this.children.push(...nodes);} replaceChildren(...nodes){this.children=nodes;} setAttribute(k,v){this[k]=v;}
  getAttribute(k){return this[k];} cloneNode(){return new Element();}
  addEventListener(){} focus(){} remove(){} querySelector(s){if(!this.selectors.has(s))this.selectors.set(s,new Element());return this.selectors.get(s);} querySelectorAll(){return [];}
}
const elements=new Map(),get=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
for(const id of ['task-mode','execution-mode'])get(id).parentElement=new Element();
globalThis.document={body:new Element(),createElement:()=>new Element(),addEventListener(){},removeEventListener(){}};
globalThis.fetch=async()=>({ok:true,json:async()=>({workspace:'/workspace',directories:[]})});globalThis.Option=class {};
const chats=[...Array.from({length:23},(_,i)=>({id:`n${i}`,title:`normal ${i}`})),...Array.from({length:12},(_,i)=>({id:`p${i}`,title:`project ${i}`,project_id:'p'}))];
const services={dom:{byId:get,escapeHTML:String},flow:{hide(){},start(){},event(){}},models:{load:async()=>{}},preferences:{getSendKey:()=> 'enter'},sessions:{list:async query=>chats.filter(chat=>chat.title.includes(query))},projects:{list:async()=>[{id:'p',name:'项目 A',path:'/p'}]},'message.renderer':{render:()=>''},trajectory:{hide(){}},'task.artifacts':{attach:()=>({update(){}})},workbench:{attach:()=>({setWorkdir(){},close(){}})}};
services['kkapps.preview']={attach:()=>({dispose(){},cancelRun(){}})};
services['plan.view']={attach:()=>({update(){}})};
apply({get:name=>services[name],provide:(name, service)=>{services[name]=service;},onDispose(){}});await new Promise(resolve=>setTimeout(resolve,0));
const history=get('chat-history'), rows=()=>history.children.filter(x=>x.className.startsWith('history-row')), section=n=>history.children.filter(x=>x.className.includes('history-section-title'))[n];
assert.equal(rows().length,10);history.children.find(x=>x.className==='history-more').onclick();assert.equal(rows().length,20);
section(0).children[0].onclick();assert.equal(rows().length,0);section(0).children[0].onclick();assert.equal(rows().length,20);
let group=history.children.find(x=>x.className==='project-sessions');assert.equal(group.children.filter(x=>x.className.startsWith('history-row')).length,10);
group.children.find(x=>x.className==='history-more').onclick();group=history.children.find(x=>x.className==='project-sessions');assert.equal(group.children.filter(x=>x.className.startsWith('history-row')).length,12);
history.children.find(x=>x.className==='project-row').children[0].onclick();assert.equal(history.children.some(x=>x.className==='project-sessions'),false);
section(1).children[0].onclick();assert.equal(history.children.some(x=>x.className==='project-row'),false);section(1).children[0].onclick();assert.equal(history.children.some(x=>x.className==='project-row'),true);

const searchPanel=get('history-search-panel'), searchToggle=get('history-search-toggle');
const searchBox=get('history-search');
searchPanel.hidden=true;
searchToggle.onclick();
assert.equal(searchPanel.hidden,false);
assert.equal(searchToggle['aria-expanded'],'true');
searchBox.value='normal 20';
searchBox.oninput({isComposing:true});
assert.equal(rows().length,20);
searchBox.oncompositionend();
await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(rows().length,1);
assert.equal(rows()[0].children[0].textContent,'normal 20');
assert.equal(history.children.some(node=>node.className==='project-row'),true);
searchPanel.onkeydown({key:'Escape',preventDefault(){}});
await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(searchPanel.hidden,true);
assert.equal(searchToggle['aria-expanded'],'false');
assert.equal(searchBox.value,'');
assert.equal(rows().length,10);
