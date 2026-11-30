// TEST ONLY: minimal DOM adapter + finite HTTP fixture. No runtime seeds.
const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const {mount,defaults}=require('./web/app.js');
function harness(){
 const nodes=new Map();let focused=null;let timerId=0;const timers=new Map();
 class Element{constructor(tag){this.tagName=tag.toUpperCase();this.nodeType=1;this.children=[];this.events={};this.value='';this.checked=false;this.hidden=false;this.dataset={};this.isConnected=true;this.classList={toggle:()=>{}};this._text='';}set textContent(v){this._text=String(v);this.children=[];}get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}append(...n){this.children.push(...n);}replaceChildren(...n){this.children=n;this._text='';}setAttribute(k,v){this[k]=v;}addEventListener(t,fn){(this.events[t]??=[]).push(fn);}async fire(t){for(const fn of this.events[t]||[])await fn({target:this,preventDefault(){}});await flush();}focus(){focused=this;}showModal(){this.open=true;}close(){this.open=false;for(const fn of this.events.close||[])fn();}reportValidity(){return true;}reset(){for(const [id,n]of nodes)if(id.startsWith('filter-')){n.value=id==='filter-site'?'any':'';n.checked=false;}}querySelectorAll(){return this.children;}}
 const html=fs.readFileSync(path.join(__dirname,'web/index.html'),'utf8');for(const m of html.matchAll(/<([a-z0-9-]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)){const e=new Element(m[1]);e.id=m[3];e.value=m[2].match(/\bvalue="([^"]*)"/)?.[1]||'';nodes.set(m[3],e);}nodes.get('filter-site').value='any';
 for(const m of html.matchAll(/data-query="([^"]+)"/g)){const e=new Element('button');e.dataset.query=m[1];nodes.get('presets').append(e);}
 const doc={createElement:t=>new Element(t),getElementById:id=>{const found=nodes.get(id);if(found)return found;const walk=e=>e.id===id?e:e.children.map(walk).find(Boolean);for(const e of nodes.values()){const result=walk(e);if(result)return result;}return null;}};
 const missing=['page-title','page-description','lead-count','results-heading'].filter(id=>!nodes.has(id));assert.deepEqual(missing,[],'harness parsed DOM ids');
 const win={fetch:null,localStorage:{getItem:()=>null,setItem:()=>{}},setTimeout:(fn,ms)=>{const id=++timerId;timers.set(id,{fn,ms});return id;},clearTimeout:id=>timers.delete(id),addEventListener:()=>{}};
 return {doc,win,nodes,timers,get focused(){return focused;}};
}
test('base navigation is passive; source filters/details and explicit trusted staging import work',async()=>{
 const h=harness();const calls=[];const row={key:'TESTONLY-base',name:'TESTONLY <unsafe>',source_status:'TESTONLY original',rating:4.1,phones:['TESTONLY phone'],source_fields:{'Примечание':'TESTONLY <note>','Вердикт':'TESTONLY verdict'},source_row:2,source_url:'https://docs.google.com/spreadsheets/d/TESTONLY/edit',source_disclaimer:'Из вашей таблицы; не новая проверка'};
 let leads=[];const snapshot={state:'ready',stale:false,refreshed_at:'2026-10-15T00:00:00Z',rows:[row]};
 const fetch=async(url,o={})=>{calls.push({url,o});if(url==='/api/base/import'){leads=[{...row,stage:'hold',imported_at:'2026-10-15T00:00:00Z'}];return {ok:true,json:async()=>({imported:1,duplicates:0})};}return {ok:true,json:async()=>url==='/api/base'||url==='/api/base/refresh'?snapshot:url==='/api/leads'?leads:[]};};
 const app=mount(h.doc,{window:h.win,fetch});await flush();assert.equal(calls.length,2);assert.ok(h.nodes.get('nav-base'),'base navigation missing');
 await h.nodes.get('nav-base').fire('click');assert.equal(calls.at(-1).url,'/api/base');assert.equal(calls.filter(c=>c.o.method).length,0);assert.equal(h.nodes.get('base-rows').children.length,1);assert.match(h.nodes.get('base-state').textContent,/1/);assert.equal(h.nodes.get('results-section').hidden,true);assert.equal(h.nodes.get('source-badge').textContent,'Google · только чтение');
 h.nodes.get('base-query').value='no match';await h.nodes.get('base-filters').fire('input');assert.equal(h.nodes.get('base-rows').children.length,0);h.nodes.get('base-query').value='';await h.nodes.get('base-filters').fire('input');
 await h.nodes.get('base-rows').children[0].children[5].children[0].fire('click');assert.match(h.nodes.get('drawer-content').textContent,/TESTONLY <note>/);assert.match(h.nodes.get('drawer-content').textContent,/TESTONLY verdict/);assert.match(h.nodes.get('drawer-content').textContent,/не новая проверка/);assert.equal(h.doc.getElementById('qualification-form'),null);
 const check=h.nodes.get('base-rows').children[0].children[0].children[0];check.checked=true;await check.fire('change');await h.nodes.get('base-import').fire('click');assert.deepEqual(JSON.parse(calls.find(c=>c.url==='/api/base/import').o.body),{keys:[row.key]});assert.equal(app.state.leads.length,1);
 await h.nodes.get('base-refresh').fire('click');assert.deepEqual(JSON.parse(calls.find(c=>c.url==='/api/base/refresh').o.body),{});
});
test('composer opens only a saved public contact with current draft; no send API is called',async()=>{
 const h=harness();const target='https://t.me/testonly_business';const lead={key:'TESTONLY',name:'TESTONLY',stage:'new',imported_at:'2026-10-15T00:00:00Z',telegram:[target],history:[]};const calls=[];
 const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>url==='/api/leads'?[lead]:[]};};
 mount(h.doc,{window:h.win,fetch});await flush();await h.nodes.get('nav-leads').fire('click');await h.nodes.get('rows').children[0].children[5].children[0].fire('click');
 const open=h.doc.getElementById('draft-open-chat');assert.ok(open,'external messenger handoff control missing');
 const input=h.doc.getElementById('draft-text');input.value='TESTONLY draft & exact';await input.fire('input');
 const url=new URL(open.href);assert.equal(url.hostname,'t.me');assert.equal(url.pathname,'/testonly_business');assert.equal(url.searchParams.get('text'),input.value);assert.equal(open.target,'_blank');assert.equal(open.rel,'noopener noreferrer');assert.equal(open.hidden,false);
 assert.equal(h.doc.getElementById('draft-send').disabled,true);assert.equal(calls.filter(c=>c.o.method).length,0);
});
test('empty search explains rejected observations separately from importable results',async()=>{
 const h=harness();const job={id:'TESTONLY',status:'partial',settings:{...defaults,rating_max:4.2,branches_min:4},results:[],progress:{stage:'finished',candidates:4,accepted:0,rejected:4},summary:{rejection_counts:{rating_above_max:4},rejected_samples:[{key:'TESTONLY',name:'TESTONLY <clinic>',rating:5,reason:'rating_above_max',maps_url:'https://yandex.ru/maps/org/testonly/123/'}],discovery:[{}]}};
 const fetch=async(url)=>({ok:true,json:async()=>url==='/api/jobs'?[job]:[]});mount(h.doc,{window:h.win,fetch});await flush();
 assert.ok(h.nodes.get('rejection-list'),'rejection panel missing');assert.match(h.nodes.get('rejection-list').textContent,/TESTONLY <clinic>/);assert.match(h.nodes.get('rejection-list').textContent,/5/);
 assert.match(h.nodes.get('empty').textContent,/условиям|отбор/);assert.match(h.nodes.get('rejection-counts').textContent,/4/);assert.equal(h.nodes.get('rows').children.length,0);assert.equal(h.nodes.get('import').disabled,true);
});
test('live test-chat states show Russian labels instead of unknown state',async()=>{
 const h=harness();const fetch=async(url,o={})=>({ok:true,json:async()=>url==='/api/test-chat'?{state:'not_checked',reason:'not_checked',messages:[],operations:[]}:url==='/api/test-chat/refresh'?{state:'refreshed',reason:'refreshed',messages:[{id:55,direction:'out',date:'2026-10-15T09:14:20Z',text:'TESTONLY'}],operations:[]}:[]});
 mount(h.doc,{window:h.win,fetch});await flush();await h.nodes.get('nav-test-chat').fire('click');await h.nodes.get('test-chat-refresh').fire('click');
 const status=h.nodes.get('test-chat-status').textContent;
 assert.doesNotMatch(status,/неизвестное состояние/);assert.match(status,/перечитан/i);
 assert.doesNotMatch(h.nodes.get('test-chat-operations').textContent,/undefined|NaN|\[object/);
});
test('discovery passes control is bounded and reaches the real search request',async()=>{
 const h=harness();const calls=[];const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>o.method?{id:'TESTONLY',status:'partial',settings:JSON.parse(o.body).settings,results:[]}:[]};};
 mount(h.doc,{window:h.win,fetch});await flush();const input=h.nodes.get('discovery-passes');assert.ok(input,'discovery passes control missing');
 assert.equal(input.value,'1');assert.match(fs.readFileSync(path.join(__dirname,'web/index.html'),'utf8'),/id="discovery-passes"[^>]*min="1"[^>]*max="6"/);
 await h.nodes.get('search-form').fire('submit');let body=JSON.parse(calls.find(x=>x.o.method).o.body);assert.equal(body.settings.discovery_passes,1);
 input.value='7';await h.nodes.get('search-form').fire('submit');assert.equal(calls.filter(x=>x.o.method).length,1,'out-of-range passes must not be sent');
 input.value='4';await h.nodes.get('search-form').fire('submit');body=JSON.parse(calls.filter(x=>x.o.method)[1].o.body);assert.equal(body.settings.discovery_passes,4);
});
test('agency preset wires rating upper bound and branch minimum into a real search request',async()=>{
 const h=harness();const calls=[];const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>o.method?{id:'TESTONLY',status:'partial',settings:JSON.parse(o.body).settings,results:[]}:[]};};
 mount(h.doc,{window:h.win,fetch});await flush();assert.ok(h.nodes.get('branches-min'),'branch minimum control missing');assert.ok(h.nodes.get('filter-rating-max'),'rating upper bound missing');assert.ok(h.nodes.get('preset-review-agency'),'agency preset missing');
 h.nodes.get('hide-networks').checked=true;h.nodes.get('filter-networks').checked=true;await h.nodes.get('preset-review-agency').fire('click');
 assert.equal(Number(h.nodes.get('discovery-passes').value),6);assert.equal(Number(h.nodes.get('branches-min').value),4);assert.equal(Number(h.nodes.get('filter-rating-max').value),4.2);assert.equal(h.nodes.get('hide-networks').checked,false);assert.equal(h.nodes.get('filter-networks').checked,false);
 await h.nodes.get('search-form').fire('submit');const body=JSON.parse(calls.find(x=>x.o.method).o.body);assert.equal(body.settings.rating_max,4.2);assert.equal(body.settings.branches_min,4);assert.equal(body.settings.hide_networks,false);await h.nodes.get('reset-filters').fire('click');assert.equal(Number(h.nodes.get('branches-min').value),1,'reset must clear branch constraint outside filters form');
});
test('composer only allows explicit source contacts and saves a local unsent draft',async()=>{
 const h=harness();let lead={key:'TESTONLY',name:'TESTONLY',stage:'new',imported_at:'2026-10-15T00:00:00Z',telegram:['https://t.me/testonly_business'],history:[]};let payload;
 const fetch=async(url,o={})=>{if(url==='/api/workspace/draft'){payload=JSON.parse(o.body);lead={...lead,revision:1,draft:{...payload,state:'local_only',sent:false}};return {ok:true,json:async()=>lead};}return {ok:true,json:async()=>url==='/api/leads'?[lead]:[]};};
 mount(h.doc,{window:h.win,fetch});await flush();await h.nodes.get('nav-leads').fire('click');await h.nodes.get('rows').children[0].children[5].children[0].fire('click');
 assert.ok(h.doc.getElementById('draft-form'));h.doc.getElementById('draft-text').value='TESTONLY local text';await h.doc.getElementById('draft-form').fire('submit');
 assert.equal(payload.recipient,'https://t.me/testonly_business');assert.equal(payload.channel,'telegram');assert.equal(payload.text,'TESTONLY local text');assert.equal(h.doc.getElementById('draft-send').disabled,true);
});
test('lead drawer renders editable local qualification without a send control',async()=>{
 const h=harness();const lead={key:'TESTONLY',name:'TESTONLY',stage:'new',priority:'high',next_action:'TESTONLY следующий шаг',imported_at:'2026-10-15T00:00:00Z',history:[]};let saved;
 const fetch=async(url,o={})=>{if(url==='/api/workspace/update'){saved=JSON.parse(o.body);return {ok:true,json:async()=>({...lead,...saved,revision:1})};}return {ok:true,json:async()=>url==='/api/leads'?[lead]:[]};};
 const app=mount(h.doc,{window:h.win,fetch});await flush();await h.nodes.get('nav-leads').fire('click');await h.nodes.get('rows').children[0].children[5].children[0].fire('click');
 const form=h.doc.getElementById('qualification-form');assert.ok(form,'local qualification form');assert.match(h.nodes.get('rows').textContent,/TESTONLY следующий шаг/);assert.match(h.nodes.get('rows').textContent,/Высокий/);
 h.doc.getElementById('lead-next-action').value='TESTONLY проверить роль';await form.fire('submit');assert.equal(saved.next_action,'TESTONLY проверить роль');assert.equal(saved.revision,0);
 assert.ok(!h.nodes.get('drawer-content').textContent.includes('Отправить сообщение'));
});
test('drawer registration is opt-in, scoped to its saved record and never sends a message',async()=>{
 const h=harness();const calls=[];const record={key:'org:TESTONLY',name:'TESTONLY business',phones:['+79000000001'],rating:4,city:'Москва'};
 const job={id:'a'.repeat(32),status:'completed',settings:defaults,results:[record]};
 let result={status:'not_found',exists:null,reason:'not_resolved_or_private',url:null};
 const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>url==='/api/jobs'?[job]:url==='/api/registration/check'?result:[]};};
 mount(h.doc,{window:h.win,fetch});await flush();
 await h.nodes.get('rows').children[0].children[5].children[0].fire('click');
 assert.equal(calls.filter(c=>c.o.method).length,0,'opening a drawer must not check numbers');
 const button=h.doc.getElementById('registration-telegram-0');assert.ok(button,'phone-registration button missing');
 await button.fire('click');const write=calls.find(c=>c.o.method);
 assert.equal(write.url,'/api/registration/check');
 assert.deepEqual(JSON.parse(write.o.body),{source:'job',job_id:job.id,key:record.key,provider:'telegram',phone:record.phones[0]});
 const output=h.doc.getElementById('registration-result-0');assert.match(output.textContent,/приватност/i);assert.doesNotMatch(output.textContent,/не зарегистрирован/i);
 result={status:'confirmed',exists:true,reason:'resolved_phone',url:'https://t.me/TESTONLY_public'};
 await button.fire('click');assert.match(output.textContent,/подтверждён/i);
 assert.ok(!calls.some(c=>/send|import|draft/.test(c.url)));
});
test('saved search exposes format-specific download links without writing or re-querying',async()=>{
 const h=harness();const calls=[];const job={id:'b'.repeat(32),status:'completed',settings:defaults,results:[{key:'TESTONLY',name:'TESTONLY export'}]};
 const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>url==='/api/jobs'?[job]:[]};};
 mount(h.doc,{window:h.win,fetch});await flush();
 const controls=h.doc.getElementById('export-controls');assert.ok(controls,'export controls missing');assert.equal(controls.hidden,false);
 assert.equal(h.doc.getElementById('export-download').href,'/api/jobs/'+job.id+'/export/xlsx');
 h.doc.getElementById('export-format').value='csv';await h.doc.getElementById('export-format').fire('change');
 assert.equal(h.doc.getElementById('export-download').href,'/api/jobs/'+job.id+'/export/csv');
 assert.equal(calls.length,2,'choosing format must not query external data');
 assert.equal(calls.filter(c=>c.o.method).length,0);
});
const flush=()=>new Promise(resolve=>setImmediate(resolve));
test('actual mount binds search, presets, filters, selection, drawer, import and leads navigation',async()=>{
 const h=harness();const $=id=>h.nodes.get(id);const calls=[];let jobs=[],leads=[];
 const record={key:'TEST-ONLY-1',name:'<img src=x onerror=alert(1)>',city:'Москва',category:'TEST ONLY',phones:[],site:'javascript:alert(1)',maps_url:'https://yandex.ru/maps/org/test/1',rating:null,reviews:null,telegram:[],vk:[],whatsapp:[],evidence:[]};
 const fetch=async(url,o={})=>{calls.push({url,o});let data;if(url==='/api/jobs'&&o.method){jobs=[{id:'test',kind:'maps',status:'partial',settings:JSON.parse(o.body).settings,results:[record],summary:{shortfall:9,limitations:['TEST ONLY shortfall']}}];data=jobs[0];}else if(url==='/api/jobs')data=jobs;else if(url==='/api/leads')data=leads;else if(url==='/api/import'){leads=[{...record,stage:'new',imported_at:'2026-10-15T00:00:00Z'}];data={imported:1,duplicates:0,leads};}else data=jobs[0];return {ok:true,json:async()=>data};};
 const app=mount(h.doc,{window:h.win,fetch});await flush();assert.equal(calls.length,2);assert.equal(h.timers.size,0);
 await $('presets').children[0].fire('click');assert.equal($('query').value,'стоматологии');
 await $('search-form').fire('submit');assert.equal(JSON.parse(calls.find(c=>c.o.method).o.body).kind,'maps');assert.equal($('rows').children.length,1);assert.match($('job-summary').textContent,/Недобор: 9/);assert.equal($('rows').children[0].children[1].children[0].textContent,record.name);
 $('filter-rating').value='4';await $('filters').fire('input');assert.equal($('rows').children.length,0);await $('reset-filters').fire('click');assert.equal($('rows').children.length,1);
 const rowCheck=$('rows').children[0].children[0].children[0].children[0];rowCheck.checked=true;await rowCheck.fire('change');assert.equal(app.state.selected.size,1);assert.equal(h.focused.id,'select-'+encodeURIComponent(record.key));
 const inspect=$('rows').children[0].children[5].children[0];await inspect.fire('click');assert.equal($('drawer').open,true);assert.equal($('drawer-title').textContent,record.name);assert.equal(h.focused,$('close-drawer'));assert.ok(!$('drawer-content').textContent.includes('javascript:'));
 await $('close-drawer').fire('click');assert.equal($('drawer').open,false);assert.equal(h.focused,inspect);
 await $('import').fire('click');assert.equal(leads.length,1);assert.equal($('lead-count').textContent,'1');assert.match($('notice').textContent,/таблица не изменена/);
 await $('nav-leads').fire('click');assert.equal(app.state.page,'leads');assert.equal($('search-section').hidden,true);assert.equal($('import').hidden,true);assert.equal($('rows').children.length,1);await $('nav-search').fire('click');assert.equal(app.state.page,'search');
});
test('active jobs schedule bounded polling, stop is wired and terminal jobs stop polling',async()=>{
 const h=harness();const calls=[];let job={id:'active',kind:'maps',status:'running',settings:defaults,results:[]};const fetch=async(url,o={})=>{calls.push(url);if(url.endsWith('/cancel'))job={...job,status:'stopping'};return {ok:true,json:async()=>url==='/api/leads'?[]:url==='/api/jobs'?[job]:job};};
 const app=mount(h.doc,{window:h.win,fetch});await flush();assert.equal(h.nodes.get('start').disabled,true);assert.equal(h.timers.size,1);assert.equal([...h.timers.values()][0].ms,2500);await h.nodes.get('stop').fire('click');assert.equal(job.status,'stopping');assert.ok(calls.includes('/api/jobs/active/cancel'));assert.equal(h.nodes.get('stop').disabled,true);
 job={...job,status:'interrupted'};await app.poll();assert.equal(h.timers.size,0);assert.match(h.nodes.get('job-summary').textContent,/возобновление не выполняется/);
});
