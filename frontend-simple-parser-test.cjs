// TESTONLY. Pure controller and settings tests; no network/accounts.
const {test}=require('node:test');const assert=require('node:assert/strict');
const ui=require('./web/simple-parser.js');
test('Google observed point is trusted only with matching public identity and never invents a network',()=>{
 const url='https://www.google.com/maps/place/Test/data=!1s0x1:0x2';
 const row={source:'google',key:'google:2',google_cid:'2',google_feature_id:'0x1:0x2',maps_url:url,name:'TESTONLY Google',city:'Москва',address:'Москва, Тестовая, 1',rating:4.1,reviews:27,branches_min:1,branch_scope:'city',evidence:[{kind:'google_public_detail',url,checked_at:'2026-11-02T09:00:00Z'}]};
 assert.equal(ui.problemPoints(row,{rating_max:4.2}).length,1);
 assert.equal(ui.branchCountLabel(row),'Найдено 1');
 assert.equal(ui.branchCountLabel({...row,chain_id:'unproven',branches_min:99,branches_exact:true,exact_city_count:99}),'Найдено 1');
 for(const change of [{key:'google:3'},{maps_url:'https://evil.example/maps?cid=2'},{evidence:[]},{reviews:-1},{address:'Казань, Тестовая, 1'},{rating:0}])assert.equal(ui.problemPoints({...row,...change},{rating_max:4.2}).length,0);
 assert.equal(ui.problemPoints(row,{rating_max:4}).length,0);
 assert.equal(ui.problemPoints(row,{rating_enabled:false,rating_max:3}).length,1);
});

test('public links reject code, credentials, local and reserved IPs',()=>{
 for(const value of ['javascript:alert(1)','data:text/html,evil','https://user:pass@example.com','http://127.1','http://2130706433','http://10.1.1.1','http://172.16.2.3','http://192.168.1.1','http://169.254.1.1','http://[::1]','http://[::ffff:127.0.0.1]','http://localhost','http://panel.local','https://example.com\\@127.0.0.1','https://example.com:444/',' https://example.com'])assert.equal(ui.safeUrl(value),null,value);
 assert.equal(ui.safeUrl('https://example.com/a?q=1'),'https://example.com/a?q=1');
 assert.equal(ui.safeUrl('https://t.me/public_name'),'https://t.me/public_name');
});
test('one-screen HTML provides stable controls and strict local assets',()=>{
 const fs=require('node:fs');const html=fs.readFileSync('./web/simple-parser.html','utf8');
 for(const id of ['query','city','limit','weak-enabled','rating-max','reviews-max','include-unrated','start','stop','export-format','export-download','rows','history','view-companies','view-history','all-history-rows','console','log-content','job-status','details'])assert.match(html,new RegExp('id="'+id+'"'));
 assert.match(html,/script-src 'self'/);assert.match(html,/style-src 'self'/);assert.doesNotMatch(html,/<style|on(?:click|load|error)=|app\.js|https:\/\//);
});
const job=(status='running')=>({id:'a'.repeat(32),kind:'maps',status,settings:{query:'TESTONLY',city:'Тест',limit:5},results:[],progress:{accepted:0},summary:{}});
test('controller restores without POST, preserves previous job on HTTP failure, cancels and exposes polling errors',async()=>{
 const calls=[];let response=[job('completed'),{...job(),id:'b'.repeat(32)}];let failure=null;
 const fetch=async(url,options={})=>{calls.push([url,options]);return {ok:!failure,status:failure?409:200,text:async()=>failure||JSON.stringify(response)}};
 const app=ui.createController({fetch});await app.load();assert.equal(app.state.current.id,'b'.repeat(32));assert.equal(calls.length,1);assert.equal(calls[0][1].method,'GET');
 response={...job('completed'),id:'b'.repeat(32)};await app.poll();
 failure='{"error":"TESTONLY raw conflict"}';await app.start({query:'test',city:'Тест'});assert.equal(app.state.current.id,'b'.repeat(32));assert.match(app.state.error,/409.*TESTONLY raw conflict/);
 failure=null;response=job('running');await app.start({query:'test',city:'Тест'});assert.equal(calls.at(-1)[1].headers['X-Repustar-Request'],'1');assert.equal(JSON.parse(calls.at(-1)[1].body).kind,'maps');
 response=job('stopping');await app.cancel();assert.match(calls.at(-1)[0],/\/cancel$/);assert.equal(app.state.current.status,'stopping');
 failure='TESTONLY upstream failed';await app.poll();assert.match(app.state.error,/TESTONLY upstream failed/);assert.equal(app.state.current.status,'stopping');
});
test('controller registration is manual and preserves exact phone/key identity',async()=>{
 const calls=[];const app=ui.createController({fetch:async(url,options)=>{calls.push([url,options]);return {ok:true,text:async()=>JSON.stringify(url==='/api/jobs'?[job('completed')]:{status:'not_found'})}}});
 await app.load();assert.equal(calls.length,1);
 await app.checkTelegram({key:'TESTONLY-key'},'+79990000000');assert.deepEqual(JSON.parse(calls[1][1].body),{source:'job',job_id:'a'.repeat(32),key:'TESTONLY-key',provider:'telegram',phone:'+79990000000'});
 assert.match(ui.registrationLabel({status:'not_found'}),/скрыт/);
});
test('manual checks accept a saved formatted international number without changing it',async()=>{
 const calls=[];const app=ui.createController({fetch:async(url,options)=>{calls.push([url,options]);return {ok:true,text:async()=>JSON.stringify(url==='/api/jobs'?[job('completed')]:{status:'unavailable'})}}});
 await app.load();await app.checkTelegram({key:'TESTONLY'},'+7 (999) 000-00-00','b'.repeat(32));
 assert.equal(JSON.parse(calls.at(-1)[1].body).phone,'+7 (999) 000-00-00');assert.equal(JSON.parse(calls.at(-1)[1].body).job_id,'b'.repeat(32));
});
test('validation rejects backend-invalid query text and accepts budget endpoints',()=>{
 for(const value of ['https://bad','www.bad','a\ncity','a\u0000b'])assert.throws(()=>ui.buildSettings({query:value,city:'Тест'}));
 assert.equal(ui.buildSettings({query:'test',city:'Тест',budget_seconds:10}).budget_seconds,10);
 assert.equal(ui.buildSettings({query:'test',city:'Тест',budget_seconds:600}).budget_seconds,600);
 assert.equal(ui.buildSettings({query:'test',city:'Тест',reviews_max:1000000001}).reviews_max,1000000001);
});
test('failed cancel and malformed poll never overwrite saved results',async()=>{
 let mode='load';const requests=[];const app=ui.createController({fetch:async(url,o)=>{requests.push(url);return {ok:mode!=='cancel',status:500,text:async()=>mode==='load'?JSON.stringify([job()]):mode==='cancel'?'TESTONLY cancel failure':'not JSON'}}});
 await app.load();mode='cancel';await app.cancel();assert.match(app.state.error,/500.*TESTONLY cancel failure/);assert.equal(app.state.current.id,'a'.repeat(32));
 mode='poll';await app.poll();assert.match(app.state.error,/not JSON/);
});
test('simple filter matches the reference without turning off retained settings',()=>{
 const on=ui.buildSettings({query:'автосервис',city:'Москва',limit:5,weak_enabled:true,rating_max:4.3,reviews_max:20,weak_match:'any',include_unrated:true});
 assert.equal(on.rating_enabled,true);assert.equal(on.reviews_max_enabled,true);assert.equal(on.reviews_max,20);assert.equal(on.weak_match,'any');assert.equal(on.include_unrated,true);
 const off=ui.buildSettings({query:'автосервис',city:'Москва',weak_enabled:false,rating_max:4.3,reviews_max:20});
 assert.equal(off.rating_enabled,false);assert.equal(off.reviews_max_enabled,false);assert.equal(off.rating_max,4.3);assert.equal(off.reviews_max,20);
 assert.equal(off.branches_enabled,false);assert.equal(off.site_enabled,false);
 for(const input of [{rating_max:6},{reviews_max:-1},{limit:0},{limit:101},{query:''},{weak_match:'bad'}])assert.throws(()=>ui.buildSettings({query:'авто',city:'Москва',...input}));
});
test('settings reject conflicts and recover persisted drafts',()=>{
 const raw={query:'авто',city:'Москва',weak_enabled:false,rating_min:5,rating_max:2,budget_seconds:600};
 assert.equal(ui.buildSettings(raw).rating_min,5);
 assert.throws(()=>ui.buildSettings({...raw,weak_enabled:true}));
 assert.throws(()=>ui.buildSettings({...raw,budget_seconds:601}));
 assert.throws(()=>ui.buildSettings({...raw,hide_networks:true,branches_enabled:true,branches_min:4}));
 assert.throws(()=>ui.buildSettings({...raw,weak_enabled:true,rating_min:0,reviews_enabled:true,reviews_min:30,reviews_max:20}));
 const store={value:null,setItem(k,v){this.value=v},getItem(){return this.value}};
 ui.saveDraft(store,raw);assert.deepEqual(ui.loadDraft(store),{...ui.defaults,...raw});
 store.value='{bad';assert.deepEqual(ui.loadDraft(store),ui.defaults);
 store.value='{"limit":300,"budget_seconds":1,"weak_enabled":"yes"}';assert.equal(ui.loadDraft(store).limit,5);assert.equal(ui.loadDraft(store).weak_enabled,true);
});
