// TESTONLY offline staged UI; no network or runtime writes.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const ui=require('./.staging/preparation-fix/web/simple-parser.js');
const rows=()=>Array.from({length:10},(_,i)=>({key:'org:'+i,preparation_status:i?'partial':'ready'}));
const job=(extra={})=>({id:'33b4af46ea10453985d64067a6a0380f',kind:'maps',status:'partial',settings:{limit:10},results:rows(),summary:{reason:'preparation_budget',preparation_pending:9},...extra});
test('row states override stale aggregate counters and pending is distinct',()=>{
 const saved=job({progress:{stage:'preparing',shortlisted:10,prepared:10},results:[{preparation_status:'ready'},...Array.from({length:2},()=>({preparation_status:'partial'})),...Array.from({length:7},()=>({preparation_status:'pending'}))]});
 const p=ui.phaseProgress(saved);assert.equal(p.prepared,1);assert.equal(p.checkedPartial,2);assert.equal(p.pending,7);assert.equal(p.percent,10);
});
test('legacy search continuation and stop protections are unchanged across providers',()=>{
 for(const kind of ['maps','google_maps','dgis']){
  const saved=job({kind,results:[],status:'cancelled',summary:{reason:'cancelled'}});
  assert.equal(ui.canResume(saved),true);
  for(const reason of ['coverage_limit','source_blocked','limit_reached'])assert.equal(ui.canResume({...saved,summary:{reason}}),false);
  assert.equal(ui.runControl({jobs:[saved],current:saved,busy:true}).disabled,true);
  assert.equal(ui.runControl({jobs:[{...saved,status:'stopping'}],current:{...saved,status:'stopping'},busy:false}).disabled,true);
 }
 const saved=job({kind:'google_maps',status:'failed',results:[],summary:{reason:'source_unavailable',source_retryable:true}});assert.equal(ui.canResume(saved),true);
 assert.equal(ui.canResume({...saved,summary:{reason:'source_unavailable'}}),false);
});
test('only ready rows are prepared; partial attempts remain separate',()=>{
 const p=ui.phaseProgress(job());
 assert.equal(p.prepared,1);assert.equal(p.checkedPartial,9);assert.equal(p.pending,0);assert.equal(p.percent,10);
 assert.match(p.label,/готово 1 из 10/);assert.match(p.label,/проверено не полностью 9/);
});
test('explicit recoverable preparation resumes same full shortlist across all providers',async()=>{
 for(const kind of ['maps','google_maps','dgis'])for(const reason of ['preparation_budget','preparation_incomplete']){
  const saved=job({kind,summary:{reason,preparation_pending:9}});
  assert.equal(ui.canResume(saved),true,kind+' '+reason);
  const calls=[];const app=ui.createController({fetch:async(url,options={})=>{calls.push({url,options});return {ok:true,status:200,text:async()=>JSON.stringify(options.method==='POST'?{...saved,status:'running'}:[saved])};}});
  app.setSource(kind);await app.load();await app.resume();
  assert.equal(calls[1].url,'/api/jobs/'+saved.id+'/resume');assert.equal(calls[1].options.body,'{}');
 }
});
test('no blanket preparation resume, unsafe statuses/reasons/pending fail closed',()=>{
 for(const status of ['completed','running','stopping','failed','blocked','unavailable'])assert.equal(ui.canResume(job({status})),false,status);
 for(const reason of ['limit_reached','coverage_limit','source_blocked','source_unavailable','cancelled'])assert.equal(ui.canResume(job({summary:{reason,preparation_pending:9}})),false,reason);
 for(const preparation_pending of [undefined,null,0,-1,'9',NaN,Infinity])assert.equal(ui.canResume(job({summary:{reason:'preparation_budget',preparation_pending}})),false);
 assert.equal(ui.canResume(job({summary:{reason:'preparation_budget',preparation_pending:9,preparation_resumable:false}})),false);
 const saved=job();assert.equal(ui.runControl({current:saved,jobs:[saved,{...saved,status:'running',id:'b'.repeat(32)}],busy:false}).disabled,true);
});
