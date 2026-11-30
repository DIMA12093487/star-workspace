'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const api=require('./.staging/social-contact-types/web/simple-parser.js');

test('typedContacts requires affirmative proof and preserves raw arrays',()=>{
 const row={telegram:['https://t.me/person_test','https://t.me/news_test','https://t.me/unknown_test','https://t.me/s/preview_test','https://t.me/posts_test/12','https://t.me/group_test','https://t.me/helper_bot'],vk:['https://vk.com/id123','https://vk.com/club123','https://vk.com/public456','https://vk.com/event789','https://vk.com/person_test','https://vk.com/unknown_test'],facts:{social_contact_types:{'https://t.me/person_test':'telegram','https://t.me/news_test':'telegram_channel','https://t.me/group_test':'telegram_group','https://t.me/helper_bot':'telegram_bot','https://vk.com/person_test':'vk'}}};
 const before=JSON.stringify(row);
 assert.deepEqual(api.typedContacts(row),{telegram:['https://t.me/person_test'],telegram_channel:['https://t.me/news_test'],vk:['https://vk.com/id123','https://vk.com/person_test'],vk_community:['https://vk.com/club123','https://vk.com/public456','https://vk.com/event789']});
 assert.equal(JSON.stringify(row),before);
});

test('shared history and mailing predicate applies typed ANY/ALL independently from phone',()=>{
 const row={telegram:['https://t.me/news_test'],vk:['https://vk.com/club123'],phones:['+79990000000'],facts:{social_contact_types:{'https://t.me/news_test':'telegram_channel'}}},entry={row};
 for(const key of ['telegram','vk'])assert.equal(api.historyMatches(entry,{[key+'_required']:true}),false,key);
 for(const key of ['telegram_channel','vk_community'])assert.equal(api.historyMatches(entry,{[key+'_required']:true}),true,key);
 assert.equal(api.historyMatches(entry,{telegram_required:true,vk_community_required:true,message_match:'any'}),true);
 assert.equal(api.historyMatches(entry,{telegram_required:true,vk_community_required:true,message_match:'all'}),false);
 assert.equal(api.historyMatches(entry,{telegram_channel_required:true,vk_community_required:true,message_match:'all',phone_required:true}),true);
 assert.equal(api.historyMatches({row:{...row,phones:[]}},{telegram_channel_required:true,message_match:'any',phone_required:true}),false);
 assert.equal(api.historyMatches({row:{telegram:['https://t.me/unknown_test'],vk:['https://vk.com/unknown_test']}},{telegram_required:true,vk_required:true,message_match:'any'}),false);
});

test('v2 payload defaults and drafts preserve typed flags without reviving legacy flags',()=>{
 for(const defaults of [api.defaults,api.historyFilterDefaults]){
  assert.equal(defaults.contact_filters_version,2);
  for(const key of ['telegram_channel_required','vk_community_required'])assert.equal(defaults[key],false);
 }
 const raw={query:'TESTONLY',city:'Москва',contact_filters_version:2,telegram_channel_required:true,vk_community_required:true,message_match:'all'};
 const payload=api.buildSettings(raw);assert.equal(payload.contact_filters_version,2);assert.equal(payload.telegram_channel_required,true);assert.equal(payload.vk_community_required,true);
 assert.throws(()=>api.buildSettings({...raw,telegram_channel_required:'true'}));
 let value;const storage={setItem(k,v){value=v},getItem(){return value}};
 api.saveDraft(storage,raw);const restored=api.loadDraft(storage);
 assert.equal(restored.telegram_channel_required,true);assert.equal(restored.vk_community_required,true);assert.equal(restored.message_match,'all');
 for(const version of [undefined,1]){
  value=JSON.stringify({...raw,contact_filters_version:version,telegram_required:true,vk_required:true});
  const legacy=api.loadDraft(storage);
  for(const key of ['telegram_required','telegram_channel_required','vk_required','vk_community_required'])assert.equal(legacy[key],false);
  assert.equal(legacy.contact_filters_version,2);
 }
 const job=api.fromJobSettings(raw);assert.equal(job.telegram_channel_required,true);assert.equal(job.vk_community_required,true);
});

test('canonical metadata and legacy fact aliases work without treating routes as proof',()=>{
 const facts={telegram_urls:['http://telegram.me/s/NEWS_TEST/123/'],telegram_url:'https://t.me/person_test/',vk_urls:['http://m.vk.com/vanity_test/'],social_contact_types:{'http://telegram.me/s/NEWS_TEST/123/':'telegram_channel','https://t.me/person_test/':'telegram','http://m.vk.com/vanity_test/':'vk_community'}};
 assert.deepEqual(api.typedContacts(facts),{telegram:['https://t.me/person_test/'],telegram_channel:['http://telegram.me/s/NEWS_TEST/123/'],vk:[],vk_community:['http://m.vk.com/vanity_test/']});
 assert.deepEqual(api.typedContacts({facts}),api.typedContacts(facts));
 assert.deepEqual(api.typedContacts({telegram:['https://t.me/s/group_test/12'],social_contact_types:{'https://t.me/group_test':'telegram_group'}}),{telegram:[],telegram_channel:[],vk:[],vk_community:[]});
});

test('typedContacts refuses unsafe hosts and non-profile routes even with claims',()=>{
 const urls=['https://t.me.evil.test/user','https://evil.test/t.me/user','https://user@t.me/name','https://t.me/share/url?url=x','https://t.me/share','https://vk.com/share.php','https://vk.com/wall-1_2','https://vk.com/away.php?to=x','https://t.me/addstickers/foo','https://t.me/iv?url=x'];
 const row={telegram:urls,vk:urls,facts:{social_contact_types:Object.fromEntries(urls.map(u=>[u,u.includes('vk.com')?'vk':'telegram']))}};
 assert.deepEqual(api.typedContacts(row),{telegram:[],telegram_channel:[],vk:[],vk_community:[]});
});
