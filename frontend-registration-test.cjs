// TESTONLY: no browser sessions, accounts or network.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const api=require('./web/app.js');

test('registration is requested only explicitly and cannot turn a lookup into a send',async()=>{
 const calls=[];
 const result={provider:'telegram',status:'confirmed',exists:true,url:'https://t.me/TESTONLY_public'};
 const app=api.createController({fetch:async(url,options={})=>{
  calls.push({url,options});
  return {ok:true,json:async()=>url==='/api/registration/check'?result:[]};
 }});
 await app.load();
 assert.equal(calls.filter(c=>c.options.method).length,0);
 const body={source:'job',job_id:'a'.repeat(32),key:'org:TESTONLY',provider:'telegram',phone:'+79000000001'};
 assert.deepEqual(await app.checkRegistration(body),result);
 const write=calls.filter(c=>c.options.method);
 assert.equal(write.length,1);
 assert.equal(write[0].url,'/api/registration/check');
 assert.deepEqual(JSON.parse(write[0].options.body),body);
 assert.ok(!calls.some(c=>/send|import|draft/.test(c.url)));
});

test('registration labels distinguish proof, scoped not-found and an unavailable lookup',()=>{
 assert.match(api.registrationLabel({status:'confirmed',exists:true}),/подтверждён/i);
 assert.doesNotMatch(api.registrationLabel({status:'confirmed',exists:null}),/подтверждён/i);
 const hidden=api.registrationLabel({status:'not_found',exists:null,reason:'not_resolved_or_private'});
 assert.match(hidden,/приватност/i);
 assert.doesNotMatch(hidden,/не зарегистрирован/i);
 assert.match(api.registrationLabel({status:'unavailable',reason:'rate_limited',retry_after:10}),/лимит/i);
});
