const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ui=require('./web/simple-parser.js');
test('two phases count shortlist then prepared, not accepted or stale summary',()=>{
 const job={status:'running',settings:{limit:10},progress:{stage:'collecting',shortlisted:4,prepared:0,accepted:0},summary:{accepted:99},results:[{preparation_status:'pending'}]};
 assert.equal(ui.phaseProgress(job).label,'Отбор компаний · отобрано 4 из 10');assert.equal(ui.phaseProgress(job).percent,40);
 job.progress={stage:'preparing',shortlisted:4,prepared:1};assert.equal(ui.phaseProgress(job).label,'Подготовка контактов · подготовлено 1 из 4');assert.equal(ui.phaseProgress(job).percent,25);
 job.progress.stage='registration';assert.match(ui.phaseProgress(job).label,/Проверка регистрации/);
 job.status='completed';job.progress.stage='finished';assert.match(ui.phaseProgress(job).label,/подготовлено 1 из 4/);
 assert.equal(ui.preparationLabel({preparation_status:'pending'}),'ожидает подготовки');assert.equal(ui.preparationLabel({preparation_status:'partial'}),'подготовлено частично');assert.equal(ui.preparationLabel({}),'');
});
test('registration evidence never claims ownership or absence from missing URLs',()=>{
 assert.match(ui.registrationCheckLabel({provider:'whatsapp',status:'confirmed',exists:true,company_identity_verified:false}),/WhatsApp.*регистрация.*подтверждена.*компании не подтверждена/);
 assert.match(ui.registrationCheckLabel({provider:'telegram',status:'confirmed',exists:null}),/не подтверждена/);
 assert.match(ui.registrationCheckLabel({provider:'vk',status:'not_found',exists:false}),/не найден.*не доказывает отсутствие/);
 assert.match(ui.registrationCheckLabel({provider:'telegram',status:'skipped',reason:'budget_exhausted',exists:null}),/не выполнена.*времени/);
 assert.match(ui.registrationCheckLabel({provider:'other',status:'future',reason:'unknown_reason'}),/other.*не определён.*unknown_reason/);
});
test('pending checks retain Russian stop and connection reasons',()=>{
 assert.match(ui.registrationCheckLabel({provider:'telegram',status:'pending',reason:'deadline_exhausted'}),/ожидает.*лимит времени/);
 assert.match(ui.registrationCheckLabel({provider:'whatsapp',status:'unavailable',reason:'no_account_session'}),/нет подключённой сессии/);
 assert.match(ui.registrationCheckLabel({provider:'telegram',status:'pending',reason:'not_prepared'}),/подготовка контактов не завершена/);
});
const contacts={phone_required:true,telegram_required:true,whatsapp_required:true,email_required:true,site_enabled:true,site_mode:'with'};
const raw={query:'TESTONLY',queries:['TESTONLY','Ещё ниша'],city:'Москва',limit:25,...contacts,ranges_mode:true,_coverage_version:3};
function noContacts(s){for(const key of Object.keys(contacts))assert.equal(s[key],key==='site_mode'?'any':false,key);}
test('contact conditions removed and stale flags cannot survive any settings path',()=>{
 const before=JSON.stringify(raw);noContacts(ui.buildSettings(raw));noContacts(ui.fromJobSettings(raw));
 const data=new Map();const storage={getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v)};
 storage.setItem('repustar.simple.draft.v1',JSON.stringify(raw));noContacts(ui.loadDraft(storage));noContacts(JSON.parse(storage.getItem('repustar.simple.draft.v1')));
 assert.equal(JSON.stringify(raw),before,'historical source untouched');
 const s=ui.buildSettings(raw);for(const k of ['ranges_mode','until_target','smart_search'])assert.equal(s[k],true);assert.deepEqual(s.queries,raw.queries);
 const html=fs.readFileSync('./web/simple-parser.html','utf8');
 for(const id of ['phone-required','telegram-required','whatsapp-required','email-required','site-enabled','site-mode','required-contacts'])assert.ok(!html.includes('id="'+id+'"'),id);
});
