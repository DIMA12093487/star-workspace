const {test}=require('node:test'),assert=require('node:assert/strict'),ui=require('./web/simple-parser.js');
const entry=(category,name='TESTONLY',extra={})=>({row:{key:'org:1',name,category,address:'Москва, Тестовая, 1',rating:4,reviews:5,...extra},query:'клиника флебологии'});
const matches=(e,q,more={})=>ui.historyMatches(e,{queries:[q],...more});
test('broad clinic query includes specialisms and medical centers, not unrelated retail',()=>{
 for(const q of ['клиника','КЛИНИКИ','клиник'])for(const category of ['Стоматологическая клиника','Офтальмологическая клиника','Медицинский центр','Медцентры','Диагностический центр','Поликлиника','Стоматология','Флебология'])assert(matches(entry(category),q),q+' / '+category);
 for(const category of ['Мебельный салон','Клининговая компания','Магазин медицинского оборудования','Ресторан'])assert(!matches(entry(category),'клиника'),category);
});
test('specific request stays specific and each typed word matters',()=>{
 assert(matches(entry('Стоматологическая клиника'),'стоматология'));
 assert(!matches(entry('Офтальмологическая клиника'),'стоматология'));
 assert(matches(entry('Детская стоматология'),'стоматология детская'));
 assert(!matches(entry('Офтальмологическая клиника'),'детская клиника'));
 assert(matches(entry('Мебельный салон'),'мебель'));
});
test('names and structured categories work; saved job queries are not company facts',()=>{
 assert(matches(entry('', 'Семейный доктор'),'семейный доктор'));
 assert(matches(entry('', 'TESTONLY', {categories:[{name:'Медицинский центр'}]}),'клиника'));
 assert(!matches(entry('Мебельный магазин'),'клиника'));
 assert(!matches(entry(''),'клиника'));
 assert(!matches(entry('Медицинский центр'),'---'));
 assert(matches(entry('Медицинский центр','Семейный доктор'),'доктор медицинский'));
});
test('broad matching never bypasses other enabled filters',()=>{
 const e=entry('Медицинский центр');
 assert(!matches(e,'клиника',{rating_enabled:true,rating_max:3.5}));
 assert(!matches(e,'клиника',{phone_required:true}));
 assert(!matches(e,'клиника',{city:'Тверь'}));
 assert(ui.historyMatches(e,{queries:[]}));
});
