// Offline UI recovery contract; no live HTTP or browser storage.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const ui=require(process.env.REPUSTAR_UI_TEST_PATH||'./web/simple-parser.js');
const job=(extra={})=>({id:'a'.repeat(32),kind:'google_maps',status:'cancelled',settings:{limit:10},results:[],summary:{reason:'cancelled'},...extra});
test('Google cancelled search offers continuation, not only Yandex',()=>{
 assert.equal(ui.canResume(job()),true);
 assert.equal(ui.runControl({jobs:[job()],current:job(),busy:false},true).label,'Продолжить');
});
test('classified transient Google failure can continue, unclassified cannot',()=>{
 for(const status of ['failed','partial']){
  assert.equal(ui.canResume(job({status,summary:{reason:'source_unavailable',source_retryable:true}})),true);
  assert.equal(ui.canResume(job({status,summary:{reason:'source_unavailable'}})),false);
 }
});
test('retryable label never overrides CAPTCHA, completion or unsupported provider',()=>{
 for(const reason of ['source_blocked','coverage_limit','limit_reached'])assert.equal(ui.canResume(job({summary:{reason,source_retryable:true}})),false);
 assert.equal(ui.canResume(job({status:'blocked',summary:{reason:'source_unavailable',source_retryable:true}})),false);
 assert.equal(ui.canResume(job({results:[{}],settings:{limit:1}})),false);
 assert.equal(ui.canResume(job({kind:'other'})),false);
});
test('resume sends only exact Google job id and empty payload',async()=>{
 const calls=[];const saved=job();
 const app=ui.createController({fetch:async(url,options={})=>{
  calls.push({url,options});const data=options.method==='POST'?{...saved,status:'running'}:[saved];
  return {ok:true,status:200,text:async()=>JSON.stringify(data)};
 }});
 app.setSource('google_maps');await app.load();await app.resume();
 assert.equal(calls.length,2);assert.equal(calls[1].url,'/api/jobs/'+saved.id+'/resume');assert.equal(calls[1].options.body,'{}');
});
