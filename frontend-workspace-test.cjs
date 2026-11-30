// TESTONLY controller requests; no runtime seeds or account calls.
const {test}=require('node:test');const assert=require('node:assert/strict');const {createController,formatRating}=require('./web/app.js');
test('ratings display a human decimal without changing source precision',()=>{assert.equal(typeof formatRating,'function');assert.equal(formatRating(4.900000095367432),'4,9');assert.equal(formatRating(null),'—');assert.equal(formatRating(5),'5,0');});
test('draft saves locally through guarded endpoint and never requests send',async()=>{
 const calls=[];const app=createController({fetch:async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>url==='/api/leads'?[]:{key:'TESTONLY',draft:{sent:false}}};}});
 assert.equal(typeof app.saveDraft,'function');await app.saveDraft({key:'TESTONLY',revision:0,channel:'telegram',recipient:'https://t.me/testonly',text:'TESTONLY'});
 assert.equal(calls[0].url,'/api/workspace/draft');assert.equal(calls.some(c=>c.url.includes('/send')),false);
});
test('qualification saves exact revision and refreshes persisted leads; connections require explicit action',async()=>{
 const calls=[];const saved={key:'TESTONLY',revision:1,stage:'qualified'};
 const app=createController({fetch:async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>url==='/api/leads'?[saved]:url==='/api/connections/check'?{providers:{telegram:{reason:'identity_verified'}}}:saved};}});
 assert.equal(typeof app.qualify,'function');assert.equal(typeof app.checkConnections,'function');
 await app.qualify({key:'TESTONLY',revision:0,stage:'qualified',priority:'normal',contact_role:'',next_action:'',note:'TESTONLY'});
 assert.equal(JSON.parse(calls[0].o.body).revision,0);assert.deepEqual(app.state.leads,[saved]);
 assert.equal(calls.some(c=>c.url==='/api/connections/check'),false);
 await app.checkConnections('telegram');assert.equal(app.state.connections.providers.telegram.reason,'identity_verified');
 assert.equal(JSON.parse(calls.at(-1).o.body).provider,'telegram');
});
