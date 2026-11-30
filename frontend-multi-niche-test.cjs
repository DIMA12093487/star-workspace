'use strict';
const assert=require('node:assert/strict');
const p=require('./web/simple-parser.js');
let checks=0;function test(name,fn){fn();checks++;console.log('PASS '+name);}
test('two queries serialize trimmed unique and first',()=>{const s=p.buildSettings({queries:[' A ','B','a'],query:'ignored'});assert.deepEqual(s.queries,['A','B']);assert.equal(s.query,'A');assert.equal(s.limit,10);});
test('legacy job migrates one',()=>{assert.deepEqual(p.fromJobSettings({query:' Old '}).queries,['Old']);});
test('multi job preserves selections',()=>{assert.deepEqual(p.fromJobSettings({query:'A',queries:['A','B']}).queries,['A','B']);});
test('empty means unrestricted and preserves intent',()=>{const s=p.buildSettings({query:'',queries:[],phone_required:true});assert.deepEqual(s.queries,[]);assert.equal(s.query,'');assert.equal(s.phone_required,true);assert.deepEqual(p.buildSettings({}).queries,[]);});
test('over twenty rejected',()=>assert.throws(()=>p.buildSettings({queries:Array.from({length:21},(_,i)=>'TESTONLY '+i)})));
test('twenty accepted',()=>assert.equal(p.buildSettings({queries:Array.from({length:20},(_,i)=>'TESTONLY '+i)}).queries.length,20));
test('unsafe query rejected',()=>assert.throws(()=>p.buildSettings({queries:['ok','https://bad.invalid']})));
test('draft exact roundtrip',()=>{const store={setItem(k,v){this[k]=v},getItem(k){return this[k]}};p.saveDraft(store,{...p.defaults,queries:['A','B'],query:'A',pending_query:'Own'});const s=p.loadDraft(store);assert.deepEqual(s.queries,['A','B']);assert.equal(s.pending_query,'Own');});
test('unrestricted history has a meaningful label',()=>{const entries=p.historyCompanies([{id:'a'.repeat(32),settings:{query:'',queries:[]},results:[{key:'org:1'}]}]);assert.equal(entries[0].query,'Без ограничения по нише');});
console.log(JSON.stringify({checks}));
