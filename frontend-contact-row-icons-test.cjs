'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const api=require('./web/simple-parser.js');
test('social captions are endpoints, not recipient types; published personal labels remain exact',()=>{
 const url='https://t.me/published_person',row={telegram:[url],social_contact_types:{[url]:'telegram'},public_contact_details:[{channel:'telegram',url,label:'Иван — менеджер'}]};
 assert.equal(api.publicContactCaption(row,'telegram',url),'t.me/published_person');
 assert.deepEqual(api.publicContactLabels(row,'telegram',url),['Иван — менеджер']);
 assert.equal(api.publicContactCaption({},'whatsapp','https://wa.me/79990000001?text=hello'),'+79990000001');
});
test('presentation distinguishes confirmed types and unknown without adding a group to personal filters',()=>{
 for(const [channel,url,type,label] of [
 ['vk','https://vk.com/id123','vk','VK ЛС'],['vk','https://vk.com/club123','vk_community','VK Сообщество'],
 ['telegram','https://t.me/person_test','telegram','Telegram ЛС'],['telegram','https://t.me/channel_test','telegram_channel','Telegram Канал'],
 ['telegram','https://t.me/sample_bot','telegram_bot','Telegram Бот'],['telegram','https://t.me/group_test','telegram_group','Telegram Группа'],
 ['vk','https://vk.com/short_name','unknown','VK · тип не подтверждён'],['telegram','https://t.me/unknown_test','unknown','Telegram · тип не подтверждён']]){
  const row={[channel]:[url],social_contact_types:{[url]:type}},before=JSON.stringify(row);
  assert.equal(api.socialContactType(row,channel,url),type);assert.equal(api.socialContactLabel(row,channel,url),label);
  assert.equal(JSON.stringify(row),before);
  if(type==='telegram_group')assert.equal(api.typedContacts(row).telegram.length,0);
 }
});
