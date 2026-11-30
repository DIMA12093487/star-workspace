// TESTONLY frontend handlers for the pinned test conversation; no real transport.
const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const {mount}=require('./web/app.js');
function harness(){
 const nodes=new Map();let focused=null;
 class Element{constructor(tag){this.tagName=tag.toUpperCase();this.nodeType=1;this.children=[];this.events={};this.value='';this.checked=false;this.hidden=false;this.disabled=false;this.dataset={};this.isConnected=true;this.classList={toggle:()=>{}};this._text='';}set textContent(v){this._text=String(v);this.children=[];}get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}append(...n){this.children.push(...n);}replaceChildren(...n){this.children=n;this._text='';}setAttribute(k,v){this[k]=v;}addEventListener(t,fn){(this.events[t]??=[]).push(fn);}async fire(t){for(const fn of this.events[t]||[])await fn({target:this,preventDefault(){}});await flush();}focus(){focused=this;}showModal(){this.open=true;}close(){this.open=false;for(const fn of this.events.close||[])fn();}reportValidity(){return true;}reset(){}querySelectorAll(){return this.children;}}
 const html=fs.readFileSync(path.join(__dirname,'web/index.html'),'utf8');
 for(const m of html.matchAll(/<([a-z0-9-]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)){const e=new Element(m[1]);e.id=m[3];e.value=m[2].match(/\bvalue="([^"]*)"/)?.[1]||'';const max=m[2].match(/\bmaxlength="(\d+)"/);if(max)e.maxLength=Number(max[1]);const end=html.indexOf('</'+m[1]+'>',m.index+m[0].length);if(end>0)e._text=html.slice(m.index+m[0].length,end).replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim();nodes.set(m[3],e);}
 for(const m of html.matchAll(/data-query="([^"]+)"/g)){const e=new Element('button');e.dataset.query=m[1];nodes.get('presets').append(e);}
 const doc={createElement:t=>new Element(t),getElementById:id=>{const found=nodes.get(id);if(found)return found;const walk=e=>e.id===id?e:e.children.map(walk).find(Boolean);for(const e of nodes.values()){const r=walk(e);if(r)return r;}return null;}};
 const win={fetch:null,localStorage:{getItem:()=>null,setItem:()=>{}},setTimeout:()=>1,clearTimeout:()=>{},addEventListener:()=>{}};
 return {doc,win,nodes,get focused(){return focused;}};
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
test('test conversation page is explicit, passive on open and never auto-sends',async()=>{
 const h=harness();const calls=[];
 const snapshot={state:'not_checked',reason:'not_checked',started_at:'2026-10-15T09:00:00+00:00',baseline:null,
   window_marker:null,checked_at:null,messages:[],operations:[],
   actor:{id:8894359133,username:'repustar'},recipient:{id:7713568726,username:'nemgmt'},
   customer_messaging_allowed:false,whatsapp_implemented:false};
 const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>url==='/api/test-chat'?snapshot:url==='/api/leads'?[]:url==='/api/jobs'?[]:snapshot};};
 const app=mount(h.doc,{window:h.win,fetch});await flush();
 assert.ok(h.nodes.get('nav-test-chat'),'separated test conversation navigation is missing');
 assert.equal(calls.some(c=>c.url==='/api/test-chat'),false,'page load must not check the test chat');
 await h.nodes.get('nav-test-chat').fire('click');
 assert.equal(calls.at(-1).url,'/api/test-chat');assert.equal(calls.at(-1).o.method,undefined);
 assert.equal(h.nodes.get('test-chat-section').hidden,false);assert.equal(h.nodes.get('search-section').hidden,true);
 assert.match(h.nodes.get('test-chat-scope').textContent,/@repustar/);
 assert.match(h.nodes.get('test-chat-scope').textContent,/@nemgmt/);
 assert.match(h.nodes.get('test-chat-status').textContent,/не проверено/);
 assert.equal(calls.filter(c=>c.o.method==='POST').length,0);
 await h.nodes.get('test-chat-form').fire('submit');
 assert.equal(calls.filter(c=>c.o.method==='POST').length,0,'typing/enter must not send');
 await h.nodes.get('test-chat-refresh').fire('click');
 const refresh=calls.find(c=>c.url==='/api/test-chat/refresh');
 assert.deepEqual(JSON.parse(refresh.o.body),{});
 await h.nodes.get('test-chat-text').fire('input');
 h.nodes.get('test-chat-text').value='TESTONLY панель';
 await h.nodes.get('test-chat-send').fire('click');
 const send=calls.find(c=>c.url==='/api/test-chat/send');
 const payload=JSON.parse(send.o.body);
 assert.deepEqual(Object.keys(payload).sort(),['operation_key','text']);
 assert.equal(payload.text,'TESTONLY панель');assert.match(payload.operation_key,uuid);
 assert.equal(h.nodes.get('test-chat-text').maxLength,1000);
 assert.equal(send.o.headers['X-Repustar-Request'],'1');
});
test('test conversation statuses stay distinct and never claim delivery or read',async()=>{
 const h=harness();
 const base={started_at:'2026-10-15T09:00:00+00:00',baseline:900,window_marker:905,checked_at:'2026-10-15T09:10:00+00:00',
   messages:[{id:901,date:'2026-10-15T09:05:00+00:00',direction:'out',text:'TESTONLY панель'},
             {id:902,date:'2026-10-15T09:06:00+00:00',direction:'in',text:'TESTONLY ответ'}],
   operations:[{operation_key:'TESTONLY',text:'TESTONLY панель',state:'sent-on-server',reason:'verified_readback',created_at:'2026-10-15T09:05:00+00:00',message_id:901,sent_at:'2026-10-15T09:05:00+00:00'}],
   actor:{id:8894359133,username:'repustar'},recipient:{id:7713568726,username:'nemgmt'},
   customer_messaging_allowed:false,whatsapp_implemented:false};
 let snapshot={...base,state:'sent-on-server',reason:'verified_readback'};
 const fetch=async(url)=>({ok:true,json:async()=>url==='/api/leads'||url==='/api/jobs'?[]:snapshot});
 const app=mount(h.doc,{window:h.win,fetch});await flush();await h.nodes.get('nav-test-chat').fire('click');
 const status=h.nodes.get('test-chat-status');
 const operations=h.nodes.get('test-chat-operations');
 assert.doesNotMatch(h.nodes.get('test-chat-section').textContent,/доставлено|прочитано/i);
 assert.match(status.textContent,/подтверждено сервером/);
 assert.match(operations.textContent,/сообщение 901/);
 assert.match(h.nodes.get('test-chat-messages').textContent,/TESTONLY ответ/);
 assert.equal(h.nodes.get('test-chat-messages').children.length,2);
 snapshot={...base,state:'unknown',reason:'timeout',operations:[{...base.operations[0],state:'unknown',reason:'timeout',message_id:null}]};
 await h.nodes.get('test-chat-refresh').fire('click');
 assert.match(status.textContent,/результат неизвестен/);
 assert.match(operations.textContent,/результат неизвестен · истёк срок операции/);
 assert.doesNotMatch(operations.textContent,/сообщение \d/);
 assert.doesNotMatch(status.textContent,/доставлено|прочитано/i);
 snapshot={...base,state:'blocked',reason:'flood_wait',retry_after:42,operations:base.operations};
 await h.nodes.get('test-chat-refresh').fire('click');
 assert.match(status.textContent,/42/);
 assert.match(status.textContent,/заблокировано сервером/);
 assert.equal(app.state.testChat.retry_after,42);
 snapshot={...base,state:'blocked',reason:'provider_rejected',retry_after:null,
   operations:[{...base.operations[0],state:'blocked',reason:'provider_rejected',message_id:null,error_name:'PeerIdInvalidError',stage:null}]};
 await h.nodes.get('test-chat-refresh').fire('click');
 assert.match(operations.textContent,/заблокировано сервером/);
 assert.match(operations.textContent,/код Telegram: PeerIdInvalidError/);
 assert.doesNotMatch(operations.textContent,/сообщение \d/);
});
test('other pages keep their existing behaviour alongside the new page',async()=>{
 const html=fs.readFileSync(path.join(__dirname,'web/index.html'),'utf8');
 for(const id of ['base-section','base-import','preset-review-agency','nav-leads','check-telegram'])assert.ok(html.includes('id="'+id+'"'),id);
 const source=fs.readFileSync(path.join(__dirname,'web/app.js'),'utf8');
 assert.match(source,/buildChatUrl/);
 assert.equal(/\/api\/test-chat\/send/.test(source),true);
});
