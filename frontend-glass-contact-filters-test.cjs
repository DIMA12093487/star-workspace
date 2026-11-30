'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
// Exercise unchanged nearby regression assertions against this staged bundle.
for(const name of ['frontend-telegram-bot-filter-test.cjs','frontend-public-contact-details-test.cjs','frontend-run-control-test.cjs','frontend-multi-niche-test.cjs','frontend-google-resume-test.cjs']){
 const filename=path.join(__dirname,name),m=new Module(filename,module);m.filename=filename;m.paths=module.paths;
 const source=fs.readFileSync(filename,'utf8').replace(/require\(['"]\.\/(?:\.staging\/[^/'"]+\/)?web\/simple-parser\.js['"]\)/g,"require('./.staging/glass-polish/web/simple-parser.js')")
 // Legacy contact-detail fixture predates the already-published bot bucket (same adapter as bot regressions).
 .replace('{telegram:[],telegram_channel:[],vk:[],vk_community:[]}','{telegram:[],telegram_channel:[],telegram_bot:[],vk:[],vk_community:[]}');
 m._compile(source,filename);
}
const api=require('./.staging/glass-polish/web/simple-parser.js');
const expected={telegram:'Telegram ЛС',telegram_channel:'Telegram Канал',telegram_bot:'Telegram Бот',vk:'VK ЛС',vk_community:'VK Сообщество'};
test('exact filter labels are shared without changing public contact captions',()=>{
 assert.deepEqual(api.contactFilterLabels,expected);
 const html=fs.readFileSync(__dirname+'/.staging/glass-polish/web/simple-parser.html','utf8');
 for(const [key,label]of Object.entries(expected))assert.match(html,new RegExp('id="'+key.replaceAll('_','-')+'-required"[^>]*>[^<]*'+label));
 assert.equal(api.socialContactLabel({telegram:['https://t.me/Fixture_BOT']},'telegram','https://t.me/Fixture_BOT'),'Telegram-бот');
});
test('staged classifiers, manual locks, ANY/ALL and physical-point dedupe remain intact',()=>{
 const url='https://t.me/Fixture_BOT',row={key:'org:123',telegram:[url]};
 assert.deepEqual(api.typedContacts(row).telegram_bot,[url]);
 assert.deepEqual(api.typedContacts({...row,locked_fields:['social_contact_types'],social_contact_types:{[url]:'telegram'}}).telegram,[url]);
 assert.equal(api.historyMatches({row},{telegram_bot_required:true}),true);
 assert.equal(api.historyMatches({row},{telegram_bot_required:true,telegram_required:true,message_match:'all'}),false);
 assert.equal(api.historyMatches({row},{telegram_bot_required:true,telegram_required:true,message_match:'any'}),true);
 assert.equal(api.buildSettings({query:'TESTONLY',telegram_bot_required:true}).telegram_bot_required,true);
 const jobs=[{id:'a'.repeat(32),kind:'maps',created_at:'2026-11-01',results:[row,row]}];
 assert.equal(api.historyCompanies(jobs).length,1);
});
