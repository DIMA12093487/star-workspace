'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ui=require('./web/simple-parser.js');
test('mailings launcher is outside the five source tabs and has no source identity',()=>{
 const html=fs.readFileSync(__dirname+'/web/simple-parser.html','utf8');
 const tabs=html.match(/<nav id="provider-tabs"[\s\S]*?<\/nav>/)[0];
 assert.equal((tabs.match(/role="tab"/g)||[]).length,5);
 assert.match(tabs,/id="provider-telegram" data-provider="telegram"/);
 assert.doesNotMatch(tabs,/open-mailings|data-provider="mailings"/);
 assert.match(html,/<dialog id="mailings" aria-labelledby="mailings-title" aria-describedby="mailings-description">/);
});
test('controller polling preserves the selected history and draft is source-independent',async()=>{
 const a={id:'a'.repeat(32),kind:'maps',status:'running',results:[],settings:{query:'TESTONLY',city:'Москва',limit:10}};
 const b={...a,id:'b'.repeat(32),status:'completed'};const calls=[];
 const controller=ui.createController({fetch:async(url,options)=>{calls.push([url,options.method]);return {ok:true,text:async()=>JSON.stringify(url==='/api/jobs'?[a,b]:url.endsWith(b.id)?b:a)};}});
 await controller.load();await controller.selectJob(b.id);await controller.poll();
 assert.equal(controller.state.current.id,b.id);assert.equal(controller.state.jobs.find(j=>j.id===a.id).status,'running');assert.ok(calls.every(([,method])=>method==='GET'));
 const data=new Map();const storage={getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v)};
 ui.saveDraft(storage,{query:'TESTONLY',city:'Казань',limit:25});assert.equal(ui.loadDraft(storage).city,'Казань');assert.equal(data.has('repustar.simple.provider'),false);
});
