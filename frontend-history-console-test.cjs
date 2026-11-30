const {test}=require('node:test');const assert=require('node:assert/strict');const ui=require('./web/simple-parser.js');
const A='a'.repeat(32),B='b'.repeat(32);
const row=(key,name)=>({key,name,phones:[],rating:4});
const old={id:B,kind:'maps',created_at:'2026-10-21T12:00:00Z',settings:{query:'TESTONLY old',city:'Москва'},results:[row('org:1','TESTONLY old duplicate'),row('org:2','TESTONLY old only')],rejected_samples:[row('org:999','TESTONLY rejected')]};
const newer={id:A,kind:'maps',created_at:'2026-10-22T12:00:00Z',settings:{query:'TESTONLY new',city:'Москва'},results:[row('org:1','TESTONLY latest'),{...row('org:3','TESTONLY excluded'),excluded:true}]};
test('history contains accepted companies across jobs, newest whole snapshot wins and source job stays bound',()=>{
 const jobs=[old,newer];const before=JSON.stringify(jobs);
 const entries=ui.historyCompanies(jobs);
 assert.deepEqual(entries.map(e=>[e.row.key,e.row.name,e.jobId,e.query]),[['org:1','TESTONLY latest',A,'TESTONLY new'],['org:2','TESTONLY old only',B,'TESTONLY old']]);
 assert.equal(JSON.stringify(jobs),before);
});
test('active search keeps polling while a completed search is selected',async()=>{
 const running={...newer,status:'running',progress:{fetched:1}},completed={...old,status:'completed'};
 const response=j=>({ok:true,status:200,text:async()=>JSON.stringify(j)});
 const ctl=ui.createController({fetch:async url=>response(url==='/api/jobs'?[running,completed]:url.endsWith(B)?completed:{...running,progress:{fetched:7}})});
 await ctl.load();await ctl.selectJob(B);await ctl.poll();
 assert.equal(ctl.state.current.id,B);assert.equal(ctl.state.jobs.find(j=>j.id===A).progress.fetched,7);
});
test('stop targets the active search without replacing the selected historical result',async()=>{
 const running={...newer,status:'running'},completed={...old,status:'completed'},posts=[];
 const response=j=>({ok:true,status:200,text:async()=>JSON.stringify(j)});
 const ctl=ui.createController({fetch:async(url,options)=>{if(options.method==='POST'){posts.push(url);return response({...running,status:'cancelled'});}return response(url==='/api/jobs'?[running,completed]:completed);}});
 await ctl.load();await ctl.selectJob(B);await ctl.cancel();
 assert.deepEqual(posts,['/api/jobs/'+A+'/cancel']);assert.equal(ctl.state.current.id,B);assert.equal(ctl.state.jobs.find(j=>j.id===A).status,'cancelled');
});
