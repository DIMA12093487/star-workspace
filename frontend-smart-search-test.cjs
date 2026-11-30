const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const ui=require('./web/simple-parser.js');
test('smart search is visible and enabled for new searches, explicit off survives draft and history',()=>{
 assert.equal(ui.defaults.smart_search,true);
 const input={...ui.defaults,query:'TESTONLY автосервис'};
 assert.equal(ui.buildSettings(input).smart_search,true);
 assert.equal(ui.fromJobSettings({query:input.query}).smart_search,true);
 assert.equal(ui.fromJobSettings({...input,smart_search:false}).smart_search,false);
 const storage={value:null,getItem(){return this.value},setItem(k,v){this.value=v}};
 ui.saveDraft(storage,{...input,smart_search:false});assert.equal(ui.loadDraft(storage).smart_search,false);
 assert.equal(ui.buildSettings({...input,smart_search:false}).smart_search,false);
 assert.throws(()=>ui.buildSettings({...input,smart_search:'true'}));
 assert.match(fs.readFileSync('web/simple-parser.html','utf8'),/id="smart-search"[^>]*type="checkbox"/);
});
test('rating display hides binary float noise without altering saved precision',()=>{
 const value=3.9000000953674316;
 assert.equal(ui.ratingLabel(value),'3,9');assert.equal(ui.ratingLabel(3.5),'3,5');assert.equal(ui.ratingLabel(5),'5');
 for(const unknown of [null,undefined,NaN,Infinity,'4'])assert.equal(ui.ratingLabel(unknown),'—');
 assert.equal(value,3.9000000953674316);
});
