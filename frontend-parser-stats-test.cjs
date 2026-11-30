const test=require('node:test');const assert=require('node:assert/strict');const ui=require('./web/simple-parser.js');
test('reviewed is not discovered pages; mean rate, anchored clock, frozen terminal and old history',()=>{
 const now=Date.parse('2026-10-22T10:00:10Z'),j={status:'running',created_at:'2026-10-22T10:00:00Z',progress:{reviewed:20,candidates:1000,fetched:99,accepted:3},results:[{}, {}, {}]};
 assert.deepEqual(ui.jobStats(j,now),{reviewed:20,accepted:3,elapsed:10,rate:2});assert.equal(ui.jobStats(j,now+2000).elapsed,12);
 for(const status of ['completed','cancelled','failed','partial'])assert.equal(ui.jobStats({...j,status,progress:{...j.progress,elapsed_seconds:4}},now+999999).elapsed,4);
 assert.equal(ui.jobStats({...j,progress:{reviewed:0,elapsed_seconds:0}},now).rate,0);
 assert.equal(ui.jobStats({status:'completed',progress:{candidates:999,fetched:50}},now).reviewed,null);
 assert.equal(ui.jobStats({...j,created_at:'2099-01-01T00:00:00Z'},now).elapsed,0);
 assert.equal(ui.durationLabel(65.9),'01:05');
});
test('selected export validates stored company references and snapshots only explicit selections',async()=>{
 const id='a'.repeat(32),other='b'.repeat(32),calls=[];const c=ui.createController({fetch:async(url,opt)=>{calls.push([url,opt]);if(url==='/api/jobs')return {ok:true,text:async()=>JSON.stringify([{id,status:'completed',results:[{key:'chosen'},{key:'no'}]},{id:other,status:'failed',results:[{key:'last'}]}])};return {ok:true,headers:{get:()=> 'attachment; filename="subset.csv"'},blob:async()=>new Blob(['ONLY SELECTED'])};}});
 await c.load();await c.exportSelected('csv',[]);assert.equal(calls.length,1);
 c.setSelected(id,'chosen',true);c.setSelected(other,'last',true);c.setSelected(id,'invented',true);assert.equal(c.state.selection.length,2);
 const result=await c.exportSelected('csv');assert.equal(await result.blob.text(),'ONLY SELECTED');assert.equal(result.filename,'subset.csv');
 const [url,opt]=calls.at(-1);assert.equal(url,'/api/exports/selected');assert.equal(opt.headers['X-Repustar-Request'],'1');assert.deepEqual(JSON.parse(opt.body),{format:'csv',selection:[{job_id:id,key:'chosen'},{job_id:other,key:'last'}]});
});
test('selected Google export rejects unverified, wrong ID and off-origin links; invalid format never POSTs',async()=>{
 const id='a'.repeat(32);let result,calls=0;const c=ui.createController({fetch:async(url)=>{if(url==='/api/jobs')return {ok:true,text:async()=>JSON.stringify([{id,status:'completed',results:[{key:'saved'}]}])};calls++;return {ok:true,text:async()=>JSON.stringify(result)};}});
 await c.load();c.setSelected(id,'saved',true);await c.exportSelected('exe');assert.equal(calls,0);
 for(const value of [{verified:false,spreadsheet_id:'id',spreadsheet_url:'https://docs.google.com/spreadsheets/d/id/edit'},{verified:true,spreadsheet_id:'wrong',spreadsheet_url:'https://docs.google.com/spreadsheets/d/id/edit'},{verified:true,spreadsheet_id:'id',spreadsheet_url:'https://evil.example/spreadsheets/d/id/edit'}]){result=value;assert.equal(await c.exportSelected('google'),null);assert.equal(c.state.selectionGoogle,null);assert.match(c.state.selectionError,/подтвердил/);}
 result={verified:true,spreadsheet_id:'id',spreadsheet_url:'https://docs.google.com/spreadsheets/d/id/edit'};assert.equal((await c.exportSelected('google')).verified,true);assert.equal(c.state.selection.length,1);
});
