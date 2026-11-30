const {test}=require('node:test'),assert=require('node:assert/strict');
const ui=require('./web/simple-parser.js');
const fields=['phone_required','whatsapp_required','telegram_required','vk_required','email_required'];
test('new explicit filters survive settings draft and history with independent phone and any/all',()=>{
 const raw={query:'TESTONLY',city:'Москва',contact_filters_version:1,phone_required:true,whatsapp_required:true,telegram_required:true,vk_required:true,email_required:true,message_match:'all',site_enabled:true,site_mode:'without'};
 const settings=ui.buildSettings(raw);
 for(const k of [...fields,'message_match','site_enabled','site_mode','contact_filters_version'])assert.equal(settings[k],raw[k],k);
 const storage={value:null,setItem(k,v){this.value=v},getItem(){return this.value}};
 ui.saveDraft(storage,raw);
 for(const candidate of [ui.fromJobSettings(settings),ui.loadDraft(storage)])for(const k of [...fields,'message_match','site_enabled','site_mode'])assert.equal(candidate[k],raw[k],k);
 const legacy=ui.fromJobSettings({...raw,contact_filters_version:undefined});for(const k of fields)assert.equal(legacy[k],false);assert.equal(legacy.site_enabled,false);
 for(const k of fields)assert.equal(ui.defaults[k],false);
 assert.equal(ui.defaults.message_match,'any');
 assert.throws(()=>ui.buildSettings({...raw,message_match:'invalid'}));
});
