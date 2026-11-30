// TESTONLY public URL fixtures, no requests or sends.
const {test}=require('node:test');const a=require('node:assert/strict');const ui=require('./web/app.js');
test('manual messenger handoff binds exact saved recipient and safely encodes a draft',()=>{
 a.equal(typeof ui.buildChatUrl,'function','manual chat handoff missing');
 const tg='https://t.me/testonly_business',wa='https://wa.me/79990000000',text='TESTONLY Привет & вопрос?\nстрока';
 let u=new URL(ui.buildChatUrl('telegram',tg,text,[tg]));a.equal(u.hostname,'t.me');a.equal(u.pathname,'/testonly_business');a.equal(u.searchParams.get('text'),text);
 u=new URL(ui.buildChatUrl('whatsapp',wa,text,[wa]));a.equal(u.hostname,'wa.me');a.equal(u.pathname,'/79990000000');a.equal(u.searchParams.get('text'),text);
 const api='https://api.whatsapp.com/send?phone=79990000000';u=new URL(ui.buildChatUrl('whatsapp',api,text,[api]));a.equal(u.pathname,'/79990000000');
 for(const [channel,target,allowed] of [['telegram',tg,[]],['telegram','https://evil.test/user',['https://evil.test/user']],['telegram','https://t.me/share',['https://t.me/share']],['telegram',tg+'/123',[tg+'/123']],['telegram','https://u:p@t.me/testonly_business',['https://u:p@t.me/testonly_business']],['whatsapp','https://wa.me/+79990000000',['https://wa.me/+79990000000']],['email',wa,[wa]]]) a.equal(ui.buildChatUrl(channel,target,text,allowed),null,target);
 a.equal(ui.buildChatUrl('telegram',tg,'x'.repeat(4001),[tg]),null);a.equal(ui.buildChatUrl('telegram',tg,text,null),null);
});
