const {test}=require('node:test');const assert=require('node:assert/strict');const ui=require('./web/simple-parser.js');
test('new searches expand by default and old one-pass drafts migrate once without weakening filters',()=>{
 assert.equal(ui.defaults.discovery_passes,6);
 const old={...ui.defaults,query:'стоматологии',city:'Москва',discovery_passes:1,rating_max:4.2,reviews_max:30,branches_enabled:true,branches_min:3,phone_required:true};
 const storage={value:JSON.stringify(old),getItem(){return this.value},setItem(k,v){this.value=v}};
 let out=ui.loadDraft(storage);assert.equal(out.discovery_passes,6);for(const key of ['rating_max','reviews_max','branches_enabled','branches_min','phone_required'])assert.equal(out[key],old[key]);
 ui.saveDraft(storage,{...out,discovery_passes:1});assert.equal(ui.loadDraft(storage).discovery_passes,1,'an explicit new one-pass choice must stay one pass');
 assert.equal(ui.buildSettings({...out,budget_seconds:60}).budget_seconds,60);
 assert.equal(ui.buildSettings(out).discovery_passes,6);
});
