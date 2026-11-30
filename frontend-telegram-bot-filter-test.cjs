'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const api=require('./.staging/telegram-bot-filter/web/simple-parser.js');
test('valid case-insensitive bot suffix is separate from person/channel; no input mutation',()=>{
 for(const suffix of ['bot','Bot','BOT']){
  const url='https://t.me/Fixture_'+suffix,row={telegram:[url]},before=JSON.stringify(row);
  assert.deepEqual(api.typedContacts(row).telegram_bot,[url]);
  assert.deepEqual(api.typedContacts(row).telegram,[]);assert.deepEqual(api.typedContacts(row).telegram_channel,[]);
  assert.equal(api.socialContactLabel(row,'telegram',url),'Telegram-бот');assert.equal(JSON.stringify(row),before);
 }
});
test('bot suffix obeys URL guards, ordinary usernames and explicit manual locks',()=>{
 const url='https://t.me/Fixture_BOT';
 for(const bad of ['https://evil.test/Fixture_BOT','https://t.me.evil.test/Fixture_BOT','https://user@t.me/Fixture_BOT','https://t.me/Fixture_BOT?start=x','https://t.me/Fixture_BOT#x','javascript:Fixture_BOT','https://t.me/bot','https://t.me/Fixture-BOT','https://t.me/Fixture_BOT/0','https://t.me:443/Fixture_BOT','https://t.me//Fixture_BOT','https://t.me/Fixture_BOT//']){
  assert.deepEqual(api.typedContacts({telegram:[bad]}).telegram_bot,[],bad);
 }
 assert.deepEqual(api.typedContacts({telegram:['https://t.me/robot_news']}).telegram_bot,[]);
 for(const fields of [{locked_fields:['social_contact_types']},{manual_fields:{social_contact_types:true}},{social_contact_type_locks:{[url]:true}},{social_contact_types_locked:['https://telegram.me/fixture_bot']},{social_contact_types_source:{[url]:'manual'}}]){
  const row={telegram:[url],facts:{...fields,social_contact_types:{[url]:'telegram'}}};
  assert.deepEqual(api.typedContacts(row).telegram_bot,[]);assert.deepEqual(api.typedContacts(row).telegram,[url]);
 }
 assert.deepEqual(api.typedContacts({telegram:[url],social_contact_types:{[url]:'telegram'}}).telegram_bot,[url]);
 assert.deepEqual(api.typedContacts({telegram:[url],locked_fields:['social_contact_types']}).telegram_bot,[]);
});
test('four-character suffix matches backend accepted username contract',()=>{assert.deepEqual(api.typedContacts({telegram:['https://t.me/aBOT']}).telegram_bot,['https://t.me/aBOT']);});
test('optional bot settings survive drafts/job restore; history and mailings use ANY/ALL',()=>{
 for(const d of [api.defaults,api.historyFilterDefaults])assert.equal(d.telegram_bot_required,false);
 const raw={query:'TESTONLY',city:'Москва',contact_filters_version:2,telegram_bot_required:true};
 assert.equal(api.buildSettings(raw).telegram_bot_required,true);
 assert.equal(api.buildSettings({query:'TESTONLY'}).telegram_bot_required,false);
 assert.throws(()=>api.buildSettings({...raw,telegram_bot_required:'true'}));
 let value;const storage={setItem(k,v){value=v},getItem(){return value}};api.saveDraft(storage,raw);
 assert.equal(api.loadDraft(storage).telegram_bot_required,true);assert.equal(api.fromJobSettings(raw).telegram_bot_required,true);
 assert.equal(api.fromJobSettings({}).telegram_bot_required,false);
 assert.equal(api.restoreContactFilters({telegram_bot_required:true}).telegram_bot_required,false);
 assert.equal(api.restoreContactFilters(raw).telegram_bot_required,true);
 const entry={row:{telegram:['https://t.me/Fixture_Bot']}};
 assert.equal(api.historyMatches(entry,{telegram_bot_required:true}),true);
 assert.equal(api.historyMatches(entry,{telegram_required:true}),false);
 assert.equal(api.historyMatches(entry,{telegram_channel_required:true}),false);
 assert.equal(api.historyMatches(entry,{telegram_required:true,telegram_bot_required:true,message_match:'any'}),true);
 assert.equal(api.historyMatches(entry,{telegram_required:true,telegram_bot_required:true,message_match:'all'}),false);
});
test('saved stale evidence projects to bot unless locked, including aliases and route identities',()=>{
 const url='https://t.me/Fixture_BOT',alias='http://telegram.me/s/fixture_bot/12/';
 for(const kind of ['unknown','telegram','telegram_channel','telegram_group','telegram_bot']){
  const row={telegram:[url,alias],social_contact_types:{[url]:kind,[alias]:'telegram'}};const before=JSON.stringify(row);
  assert.deepEqual(api.typedContacts(row).telegram_bot,[url,alias]);assert.deepEqual(api.typedContacts(row).telegram,[]);assert.deepEqual(api.typedContacts(row).telegram_channel,[]);assert.equal(JSON.stringify(row),before);
 }
 for(const source of [{manual_fields:['social_contact_types']},{social_contact_types_locked:true},{locked_fields:{[url]:true}},{social_contact_type_locks:{[alias]:true}}]){
  const row={telegram:[url],...source,social_contact_types:{[url]:'telegram_channel'}};
  assert.deepEqual(api.typedContacts(row).telegram_bot,[]);assert.deepEqual(api.typedContacts(row).telegram_channel,[url]);
 }
 assert.equal(api.historyMatches({row:{telegram:[url]}},{telegram_bot_required:true,phone_required:true}),false);
 assert.equal(api.historyMatches({row:{telegram:[url],phones:['+79990000000']}},{telegram_bot_required:true,phone_required:true}),true);
 assert.equal(api.historyMatches({row:{}},{telegram_bot_required:true}),false);
 for(const raw of ['https://t.me/'+('a'.repeat(30))+'bot','https://t.me/2Fixture_bot','https://t.me/Fixture_bot?start=1','https://t.me/Fixture_bot/00'])assert.deepEqual(api.typedContacts({telegram:[raw]}).telegram_bot,[],raw);
});
