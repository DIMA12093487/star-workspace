'use strict';
const {test}=require('node:test');const assert=require('node:assert/strict');
const api=require('./.staging/social-contact-types/web/simple-parser.js');
test('unknown and conflicting social proof fail closed like backend',()=>{
 for(const declared of ['unknown','telegram','vk',null]){
  const row={vk:['https://vk.com/club123'],social_contact_types:{'https://vk.com/club123':declared}};
  assert.deepEqual(api.typedContacts(row).vk_community,[]);
 }
 const row={telegram:['https://t.me/fixture_test','https://telegram.me/fixture_test'],social_contact_types:{'https://t.me/fixture_test':'telegram','https://telegram.me/fixture_test':'telegram_channel'}};
 assert.deepEqual(api.typedContacts(row),{telegram:[],telegram_channel:[],vk:[],vk_community:[]});
});
test('public profile URL restrictions match backend',()=>{
 const row={telegram:['https://t.me/contact','https://t.me/invoice','https://t.me/fixture_test?start=abc'],vk:['https://vk.me/-123','https://vk.com/id123?foo=bar'],social_contact_types:{'https://t.me/contact':'telegram','https://t.me/invoice':'telegram','https://t.me/fixture_test?start=abc':'telegram'}};
 assert.deepEqual(api.typedContacts(row),{telegram:[],telegram_channel:[],vk:[],vk_community:['https://vk.me/-123']});
});
