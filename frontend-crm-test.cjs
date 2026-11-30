'use strict';
// TESTONLY fixtures. No real server, accounts, leads or runtime store.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const source='./web/crm-app.js';
function fixture({role='owner',mode='local_owner'}={}) {
 const calls=[]; const snapshot={customers:[],deals:[],tasks:[],employees:[{id:'local-owner',name:'TESTONLY',role:'owner',active:true}],stages:[{id:'new',title:'Новый контакт',color:'#eaf1f8'}],analytics:{},meta:{}};
 const actor={id:role==='owner'?'local-owner':'test-manager',name:'TESTONLY',role};
 const fetch=async(url,options={})=>{calls.push({url,options,body:options.body?JSON.parse(options.body):null});return {ok:true,status:200,json:async()=>url.endsWith('/session')?{actor,auth_mode:mode,setup_required:mode==='local_owner'}:url.endsWith('/workspace')?structuredClone(snapshot):{}};};
 return {calls,snapshot,fetch};
}
test('session precedes one workspace GET; no automatic mutation or source sync',async()=>{
 const {createController}=require(source), f=fixture(),app=createController({fetch:f.fetch});
 await app.load(); assert.deepEqual(f.calls.map(x=>x.url),['/api/crm/session','/api/crm/workspace']);
 assert.ok(f.calls.every(x=>!x.options.method)); assert.equal(app.state.session.auth_mode,'local_owner');
 assert.equal(app.state.view,'today'); app.navigate('customers');assert.equal(app.state.view,'customers');
 assert.throws(()=>app.navigate('outbox'));assert.ok(f.calls.every(x=>x.options.credentials==='same-origin'));
});
test('customer handlers validate, guard concurrent writes and reload authoritative revisions',async()=>{
 const {createController}=require(source),f=fixture();let release;
 const app=createController({fetch:async(url,o)=>{if(url.endsWith('/customers/create')){f.calls.push({url,options:o,body:JSON.parse(o.body)});return new Promise(r=>{release=()=>{f.snapshot.customers.push({id:'c-test',name:'TESTONLY',revision:1});r({ok:true,json:async()=>({customer:f.snapshot.customers[0]})});};});}return f.fetch(url,o);}});
 await app.load();assert.equal(await app.customerCreate({name:'  '}),false);assert.match(app.state.error,/название/i);
 const pending=app.customerCreate({name:'TESTONLY',phone:'',email:'',notes:''});
 assert.equal(app.state.busy,true);assert.equal(await app.customerCreate({name:'duplicate'}),false);
 release();assert.equal(await pending,true);assert.equal(app.state.workspace.customers[0].revision,1);
 const call=f.calls.find(x=>x.body?.name==='TESTONLY');assert.equal(call.options.headers['X-Repustar-Request'],'1');assert.equal(call.options.headers['Content-Type'],'application/json');assert.equal(call.options.credentials,'same-origin');
 await app.customerUpdate({id:'c-test',revision:1,notes:'Заметка'});assert.equal(f.calls.find(x=>x.url.endsWith('/customers/update')).body.revision,1);
 await app.sourceSync();assert.equal(f.calls.filter(x=>x.url.endsWith('/source-sync')).length,1);
});
test('deal create/move use integer kopeks and exact optimistic revision; tasks complete/reschedule',async()=>{
 const {createController,parseMoney,formatMoney}=require(source),f=fixture(),app=createController({fetch:f.fetch});await app.load();
 assert.equal(parseMoney('1234,56'),123456);assert.equal(parseMoney('0.01'),1);assert.equal(parseMoney(''),null);assert.equal(formatMoney(123456),'1 234,56 ₽');
 for(const bad of ['-1','1.001','NaN','1e3','9007199254740992'])assert.throws(()=>parseMoney(bad));
 await app.dealCreate({customer_id:'c-test',title:'TESTONLY',amount_kopeks:123456});await app.dealMove({id:'d-test',revision:4,stage:'contacted'});
 await app.taskCreate({title:'TESTONLY',due_at:'2026-10-15T12:00:00+03:00'});await app.taskUpdate({id:'t-test',revision:3,status:'done'});await app.taskUpdate({id:'t-test',revision:4,due_at:'2026-10-16T12:00:00+03:00'});
 assert.deepEqual(f.calls.filter(x=>x.body).map(x=>x.url),['/api/crm/deals/create','/api/crm/deals/move','/api/crm/tasks/create','/api/crm/tasks/update','/api/crm/tasks/update']);
 assert.equal(f.calls.find(x=>x.url.endsWith('/deals/move')).body.revision,4);
 await app.paymentRecord({deal_id:'d-test',amount_kopeks:100,paid_at:'2026-10-15T12:00:00+03:00',operation_key:'test-only-uuid'});
 await app.expenseRecord({amount_kopeks:10,incurred_at:'2026-10-15T12:00:00+03:00',kind:'direct',operation_key:'test-only-expense'});
 assert.equal(f.calls.at(-2).body.kind,'direct');
});
test('401 clears data, 403 and conflicts never fabricate state; refresh is explicit',async()=>{
 const {createController}=require(source), f=fixture();let status=409;
 const app=createController({fetch:async(u,o)=>o?.method?{ok:false,status,json:async()=>({error:'TESTONLY rejected'})}:f.fetch(u,o)});await app.load();
 const old=structuredClone(app.state.workspace);assert.equal(await app.customerUpdate({id:'c-test',revision:1,notes:'preserve'}),false);assert.deepEqual(app.state.workspace,old);assert.match(app.state.error,/Конфликт/);
 status=403;await app.paymentRecord({});assert.match(app.state.error,/прав/);status=401;await app.taskCreate({title:'TESTONLY'});assert.equal(app.state.workspace,null);assert.equal(app.state.session.auth_mode,'login_required');
});
test('documents read config/list, issuer writes and generation exposes precise gaps, safe downloads only',async()=>{
 const {createController,safeDownload}=require(source),f=fixture();let missing=true;
 const app=createController({fetch:async(u,o)=>{if(u.endsWith('/documents/config'))return {ok:true,json:async()=>({issuer:{},missing_issuer_fields:['tax_id'],templates:[]})};if(u.endsWith('/documents'))return {ok:true,json:async()=>({documents:[]})};if(u.endsWith('/documents/generate')&&missing)return {ok:false,status:400,json:async()=>({error:'Не хватает реквизитов',missing_fields:['customer.tax_id']})};return f.fetch(u,o);}});
 await app.load();await app.loadDocuments();assert.deepEqual(app.state.config.missing_issuer_fields,['tax_id']);assert.deepEqual(app.state.documents,[]);
 await app.saveIssuer({legal_name:'TESTONLY',tax_id:'',legal_address:'',bank_details:'',signatory:''});
 assert.equal(await app.generateDocument({deal_id:'d-test',template_id:'service_contract',draft:true,operation_key:'TESTONLY'}),false);assert.match(app.state.error,/customer.tax_id/);
 missing=false;assert.equal(await app.generateDocument({deal_id:'d-test',template_id:'service_contract',draft:true,operation_key:'TESTONLY'}),true);
 assert.equal(safeDownload('https://evil.test/a'),null);assert.equal(safeDownload('/api/crm/documents/abcd/download'),'/api/crm/documents/abcd/download');assert.equal(safeDownload('javascript:alert(1)'),null);
});
test('auth setup/login/invite acceptance/logout use session readback and never store secrets',async()=>{
 const {createController,inviteToken}=require(source),f=fixture({mode:'authenticated'}),app=createController({fetch:f.fetch});
 await app.load();await app.authenticate('login',{login:'TESTONLY',password:'TESTONLY-fixture'});await app.authenticate('setup',{login:'TESTONLY',name:'TESTONLY',password:'TESTONLY-fixture'});await app.authenticate('accept-invite',{token:'TESTONLY-invite',password:'TESTONLY-fixture'});await app.logout();
 assert.ok(f.calls.some(x=>x.url.endsWith('/auth/accept-invite')));assert.equal(app.state.workspace,null);
 assert.equal(inviteToken('http://localhost/crm#invite=abc123'),'abc123');assert.equal(inviteToken('http://localhost/crm?invite=abc123'),'abc123');
 const owner=createController({fetch:async(u,o)=>u.endsWith('/users/invite')?{ok:true,json:async()=>({invite_path:'/crm#invite=TESTONLY',expires_at:'TESTONLY'})}:f.fetch(u,o)});await owner.load();await owner.invite({login:'TESTONLY',name:'TESTONLY'});assert.equal(owner.state.invitation.invite_path,'/crm#invite=TESTONLY');
});
// DOM tests exercise real event handlers, not a hand-written mock DOM.
const path=require('node:path');
const {JSDOM}=require(require.resolve('jsdom',{paths:[path.join(process.env.LOCALAPPDATA||'', 'hermes','cache','scratch','crm-ui-tools','node_modules'),process.cwd()]}));
const settle=()=>new Promise(r=>setTimeout(r,20));
function dom(){return new JSDOM('<!doctype html><html lang="ru"><body><div id="crm-root"></div></body></html>',{url:'http://localhost/crm'});}
test('real UI customer create/detail/edit/back, navigation, manual source-sync and draft retention on conflict',async()=>{
 const {mount}=require(source),f=fixture(),d=dom();let reject=false;
 const app=mount(d.window.document,{fetch:async(u,o)=>{if(u.endsWith('/customers/create')){const b=JSON.parse(o.body);f.snapshot.customers.push({...b,id:'c-dom',revision:0,source_status:'Источник TESTONLY',source_links:[]});return {ok:true,json:async()=>({customer:f.snapshot.customers[0]})};}if(u.endsWith('/customers/update')&&reject)return {ok:false,status:409,json:async()=>({error:'conflict'})};return f.fetch(u,o);}});await app.ready;
 const doc=d.window.document;doc.querySelector('[data-view="customers"]').click();
 const form=doc.querySelector('[data-form="customer-create"]');assert.ok(form);form.elements.name.value='TESTONLY DOM';form.dispatchEvent(new d.window.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.match(doc.body.textContent,/TESTONLY DOM/);doc.querySelector('[data-customer="c-dom"]').click();
 assert.match(doc.body.textContent,/Источник TESTONLY/);const edit=doc.querySelector('[data-form="customer-edit"]');edit.elements.notes.value='Сохранить при конфликте';reject=true;edit.dispatchEvent(new d.window.Event('submit',{bubbles:true,cancelable:true}));await settle();assert.match(doc.body.textContent,/Конфликт/);assert.equal(doc.querySelector('[data-form="customer-edit"]').elements.notes.value,'Сохранить при конфликте');
 doc.querySelector('[data-action="back-customers"]').click();assert.ok(doc.querySelector('[data-form="customer-create"]'));doc.querySelector('[data-action="source-sync"]').click();await settle();assert.equal(f.calls.filter(x=>x.url.endsWith('/source-sync')).length,1);
 doc.querySelector('[data-view="analytics"]').click();assert.match(doc.body.textContent,/Нет данных/);assert.equal(doc.querySelectorAll('svg rect').length,0);
 d.window.close();
});
test('DOM funnel create/move, task complete/reschedule, owner payment and expense forms submit live contract bodies',async()=>{
 const {mount}=require(source),f=fixture(),d=dom();f.snapshot.customers=[{id:'c-dom',name:'TESTONLY customer',revision:0}];f.snapshot.deals=[{id:'d-dom',customer_id:'c-dom',title:'TESTONLY deal',stage:'new',amount_kopeks:1000,revision:2}];f.snapshot.stages.push({id:'contacted',title:'Контакт установлен',color:'#eaf1f8'});f.snapshot.tasks=[{id:'t-dom',title:'TESTONLY task',status:'open',revision:1,due_at:'2020-01-01T10:00:00+03:00'}];
 const app=mount(d.window.document,{fetch:f.fetch});await app.ready;const doc=d.window.document;const submit=async(key,values)=>{const form=doc.querySelector('[data-form="'+key+'"]');assert.ok(form,key);for(const [k,v]of Object.entries(values))form.elements.namedItem(k).value=v;form.dispatchEvent(new d.window.Event('submit',{bubbles:true,cancelable:true}));await settle();};
 doc.querySelector('[data-view="funnel"]').click();await submit('deal-create',{customer_id:'c-dom',title:'New TESTONLY',amount:'19,99'});assert.equal(f.calls.find(x=>x.url.endsWith('/deals/create')).body.amount_kopeks,1999);
 await submit('deal-move-d-dom',{stage:'contacted'});assert.equal(f.calls.find(x=>x.url.endsWith('/deals/move')).body.revision,2);
 await submit('payment-d-dom',{amount:'0,01',paid_at:'2026-10-15T10:00'});assert.equal(f.calls.find(x=>x.url.endsWith('/payments/record')).body.amount_kopeks,1);
 doc.querySelector('[data-view="tasks"]').click();await submit('task-create',{title:'TESTONLY new',due_at:'2026-10-16T10:00'});assert.match(f.calls.find(x=>x.url.endsWith('/tasks/create')).body.due_at,/Z$/);
 doc.querySelector('[data-complete="t-dom"]').click();await settle();assert.equal(f.calls.find(x=>x.body?.status==='done').body.revision,1);
 await submit('task-reschedule-t-dom',{due_at:'2026-10-20T10:00'});assert.ok(f.calls.some(x=>x.url.endsWith('/tasks/update')&&x.body.due_at));
 doc.querySelector('[data-view="analytics"]').click();await submit('expense-record',{amount:'10,10',incurred_at:'2026-10-15T10:00',kind:'direct'});assert.equal(f.calls.find(x=>x.url.endsWith('/expenses/record')).body.amount_kopeks,1010);
 d.window.close();
});
module.exports={fixture};
