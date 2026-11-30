'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const api=require('./.staging/social-enrichment/web/simple-parser.js');
test('public roles preserve exact labels, dedupe labels and do not mutate contacts',()=>{
 const row={telegram:['https://t.me/test_person'],facts:{public_contact_details:[{channel:'telegram',url:'https://t.me/test_person',label:'Менеджер — Иван'},{channel:'telegram',url:'https://t.me/test_person',label:'Менеджер — Иван'},{channel:'telegram',url:'https://t.me/test_person',label:'Заказы <b>лично</b>'}]}};
 const before=JSON.stringify(row);
 assert.deepEqual(api.publicContactLabels(row,'telegram','https://t.me/test_person'),['Менеджер — Иван','Заказы <b>лично</b>']);
 assert.deepEqual(api.publicContactLabels(row,'vk','https://t.me/test_person'),[]);
 assert.equal(JSON.stringify(row),before);
});
test('root/nested facts, all five channels and unsafe endpoints are handled without inference',()=>{
 for(const [channel,url] of [['telegram','https://t.me/person_test'],['vk','https://vk.com/id123'],['whatsapp','https://wa.me/79990000001'],['email','office@example.com'],['phone','+79990000001']]){
  const row={public_contact_details:[{channel,url,label:'  Точное описание  '}],facts:{public_contact_details:[{channel,url,label:'Вторая роль'}]}};
  assert.deepEqual(api.publicContactLabels(row,channel,url),['  Точное описание  ','Вторая роль']);
  assert.deepEqual(api.publicContactLabels(row,channel,url+'other'),[]);
 }
 for(const [channel,url] of [['telegram','javascript:alert(1)'],['vk','https://user:pass@vk.com/id123'],['telegram','https://127.0.0.1/a'],['email','x@example.com?subject=bad'],['phone','+7999;ext=1'],['fax','https://example.com']])assert.deepEqual(api.publicContactLabels({public_contact_details:[{channel,url,label:'unsafe'}]},channel,url),[]);
 const row={telegram:['https://t.me/person_test'],public_contact_details:[{channel:'telegram',url:'https://t.me/person_test',label:'Менеджер — Иван'}]};
 assert.deepEqual(api.typedContacts(row),{telegram:[],telegram_channel:[],vk:[],vk_community:[]});
});
test('same phone across 8, 7, plus and formatting has one identity and distinct compact roles',()=>{
 const row={public_contact_details:[{channel:'phone',url:'tel:84957406799',label:'Заказы'},{channel:'phone',url:'tel:+74957406799',label:'Заказы'},{channel:'phone',url:'74957406799',label:'Сотрудничество'}]};
 for(const raw of ['+7 (495) 740-67-99','84957406799','+74957406799'])assert.deepEqual(api.publicContactLabels(row,'phone',raw),['Заказы','Сотрудничество']);
 assert.deepEqual(api.publicContactLabels(row,'phone','74957406798'),[]);
});
