'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const api=require('./web/simple-parser.js');
test('source tabs expose four equally accessible panels without subtitle',()=>{
 const html=fs.readFileSync(__dirname+'/web/simple-parser.html','utf8');
 for(const source of ['yandex','google','2gis','avito'])assert.match(html,new RegExp('id="provider-'+source+'"'));
 assert.doesNotMatch(html,/Сбор организаций с Яндекс.Карт/);
});
const jobId='a'.repeat(32),sheetId='TESTONLY_sheet_123';
const sheet={spreadsheet_id:sheetId,spreadsheet_url:'https://docs.google.com/spreadsheets/d/'+sheetId+'/edit',title:'TESTONLY',rows:1,cached:false,verified:true};
test('Google export posts protected empty JSON and retains current results',async()=>{
 const calls=[];const c=api.createController({fetch:async(url,options)=>{calls.push({url,options});return {ok:true,text:async()=>JSON.stringify(sheet)};}});
 c.state.current={id:jobId,results:[{name:'TESTONLY'}]};const previous=c.state.current;
 const result=await c.exportGoogle(jobId);assert.equal(result.spreadsheet_url,sheet.spreadsheet_url);assert.equal(c.state.current,previous);
 assert.equal(calls[0].url,'/api/jobs/'+jobId+'/export/google');assert.equal(calls[0].options.method,'POST');assert.equal(calls[0].options.body,'{}');assert.equal(calls[0].options.headers['X-Repustar-Request'],'1');assert.equal(c.state.busy,false);
});
test('Google rejects unverified responses, mismatched IDs and arbitrary URLs',async()=>{
 for(const change of [{verified:false},{spreadsheet_url:'https://evil.example/sheet'},{spreadsheet_id:'other'},{spreadsheet_url:'https://docs.google.com:443/spreadsheets/d/'+sheetId+'/edit'},{spreadsheet_url:'https://user@docs.google.com/spreadsheets/d/'+sheetId+'/edit'}]){
  const c=api.createController({fetch:async()=>({ok:true,text:async()=>JSON.stringify({...sheet,...change})})});
  assert.equal(await c.exportGoogle(jobId),null);assert.ok(c.state.error);assert.equal(c.state.googleExport,null);
 }
});
test('Google HTTP errors stay informative without a saved link',async()=>{
 const c=api.createController({fetch:async()=>({ok:false,status:503,text:async()=>JSON.stringify({error:'TESTONLY unavailable'})})});
 assert.equal(await c.exportGoogle(jobId),null);assert.match(c.state.error,/HTTP 503.*TESTONLY unavailable/);assert.equal(c.state.googleExport,null);
});
