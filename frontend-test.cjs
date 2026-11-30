// TEST ONLY: finite HTTP fixtures, never runtime seed.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
test('browser surface has accessible working controls and no unsafe templating',()=>{
 const html=fs.readFileSync(path.join(__dirname,'web/index.html'),'utf8');
 const css=fs.readFileSync(path.join(__dirname,'web/style.css'),'utf8');const js=fs.readFileSync(source,'utf8');
 for(const id of ['search-form','query','city','limit','start','stop','history','select-all','import','rows','drawer','close-drawer','nav-search','nav-leads','error','filters'])assert.ok(html.includes('id="'+id+'"'),id);
 assert.match(html,/<dialog/);assert.match(html,/Клиентская таблица не изменяется/);assert.match(css,/@media/);assert.match(css,/44px/);
 assert.doesNotMatch(js,/innerHTML|\beval\s*\(|\.insertAdjacentHTML/);assert.doesNotMatch(html,/бесплатно|free.?50|демо-компани/i);
 assert.equal(typeof require(source).mount,'function');assert.match(js,/mount\(root\.document\)/);
});
test('refresh prunes selection and preserves chosen job; poll cannot race newer selection',async()=>{
 const {createController,defaults}=require(source);let jobs=[{id:'new',settings:defaults,status:'completed',results:[]},{id:'old',settings:defaults,status:'completed',results:[{key:'obsolete'}]}];let resolvePoll;let delayed=false;
 const fetch=async(url)=>{if(delayed&&url==='/api/jobs'){delayed=false;return new Promise(resolve=>{resolvePoll=()=>resolve({ok:true,json:async()=>[...jobs]});});}return {ok:true,json:async()=>url==='/api/jobs'?jobs:url==='/api/leads'?[]:jobs.find(j=>url.endsWith(j.id))};};
 const app=createController({fetch});await app.load();await app.selectJob('old');app.selectVisible([{key:'obsolete'}],true);jobs=jobs.map(j=>({...j,results:[]}));await app.load();assert.equal(app.state.current.id,'old');assert.equal(app.state.selected.size,0);
 delayed=true;const polling=app.poll();await app.selectJob('new');resolvePoll();await polling;assert.equal(app.state.current.id,'new');
});
test('late poll cannot overwrite launched job and concurrent polls are coalesced',async()=>{
 const {createController,defaults}=require(source);const pending=[];let reads=0;
 const fetch=async(url,o={})=>{if(o.method)return {ok:true,json:async()=>({id:'new',status:'running',settings:defaults,results:[]})};if(url==='/api/leads')return {ok:true,json:async()=>[]};reads++;if(reads===1)return {ok:true,json:async()=>[]};return new Promise(resolve=>{pending.push(()=>resolve({ok:true,json:async()=>[]}));});};
 const app=createController({fetch});await app.load();const old=app.poll();const duplicate=app.poll();await app.start(defaults);for(const resolve of pending)resolve();await old;await duplicate;assert.equal(reads,2);assert.equal(app.state.jobs[0].id,'new');assert.equal(app.state.jobs[0].status,'running');
});
const source=path.join(__dirname,'web/app.js');
test('select persisted job, select visible, import selected, stop and poll use real endpoints',async()=>{
 const {createController,defaults}=require(source);const calls=[];
 const company={key:'TEST-ONLY-1',name:'TEST ONLY',rating:null,reviews:null};
 let job={id:'job1',status:'running',settings:defaults,results:[company]};
 const fetch=async(url,o={})=>{calls.push({url,o});let data=url==='/api/jobs'?[job]:url==='/api/leads'?[company]:url==='/api/import'?{imported:1,duplicates:0,leads:[company]}:job;return {ok:true,json:async()=>data};};
 const app=createController({fetch});await app.load();await app.selectJob('job1');
 app.selectVisible([company],true);assert.deepEqual([...app.state.selected],['TEST-ONLY-1']);
 await app.importSelected();assert.match(app.state.error,/поиск/); // do not race a live collection
 job={...job,status:'partial'};await app.poll();await app.importSelected();
 const imp=calls.find(c=>c.url==='/api/import');assert.deepEqual(JSON.parse(imp.o.body),{job_id:'job1',keys:['TEST-ONLY-1']});
 assert.equal(app.state.leads.length,1);assert.equal(app.state.selected.size,0);
 job={...job,status:'stopping'};await app.stop();assert.equal(calls.at(-1).url,'/api/jobs/job1/cancel');assert.equal(app.state.current.status,'stopping');
});
test('errors stay visible, invalid links rejected, unknown filters never become zero',async()=>{
 const {createController,safeUrl,filterRecords}=require(source);
 const app=createController({fetch:async()=>({ok:false,status:403,json:async()=>({error:'TEST denied'})})});await app.load();assert.equal(app.state.error,'TEST denied');
 assert.equal(safeUrl('javascript:alert(1)'),null);assert.equal(safeUrl('https://yandex.ru.evil.test/maps/1',true),null);assert.equal(safeUrl('https://example.org/maps',true),null);assert.ok(safeUrl('https://yandex.ru/maps/org/test/1',true));
 const rows=[{key:'unknown',rating:null,reviews:null,phones:[]},{key:'known',rating:4.5,reviews:20,phones:['+70000000000'],site:'https://example.org'}];
 assert.equal(filterRecords(rows,{rating_min:4}).length,1);assert.equal(filterRecords(rows,{reviews_min:1}).length,1);assert.equal(filterRecords(rows,{}).length,2);
 assert.equal(filterRecords(rows,{phone_required:true}).length,1);assert.equal(filterRecords(rows,{site_mode:'without'}).length,1);
});
test('load reads saved state only; start sends exact maps settings and guarded JSON',async()=>{
 assert.ok(fs.existsSync(source),'frontend implementation missing');
 const {createController,defaults}=require(source);
 const calls=[]; const job={id:'test-job',kind:'maps',status:'running',settings:defaults,results:[]};
 const fetch=async(url,options={})=>{calls.push({url,options});return {ok:true,json:async()=>url==='/api/leads'?[]:url==='/api/jobs'&&!options.method?[]:job};};
 const app=createController({fetch});await app.load();
 assert.deepEqual(calls.map(c=>c.url),['/api/jobs','/api/leads']);assert.ok(calls.every(c=>!c.options.method));
 await app.start(defaults);const request=calls.at(-1);
 assert.equal(request.options.headers['X-Repustar-Request'],'1');
 assert.equal(request.options.headers['Content-Type'],'application/json');
 assert.deepEqual(JSON.parse(request.options.body),{kind:'maps',settings:defaults});
 assert.equal(app.state.current.id,'test-job');assert.equal(app.state.jobs.length,1);
});
