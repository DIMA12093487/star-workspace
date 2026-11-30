'use strict';
const assert=require('node:assert/strict');
const p=require('./web/simple-parser.js');
const row=(id,category,extra={})=>({key:'org:'+id,org_id:String(id),name:'TESTONLY '+id,category,address:'Москва, Тестовая, '+id,rating:4,reviews:5,...extra});
const job=(c,date,results)=>({id:c.repeat(32),kind:'maps',created_at:date,settings:{query:'клиника',city:'Москва'},results});
const jobs=[job('a','2026-11-02T09:00:00Z',[row(1,'Стоматология',{phones:['+79990000001'],emails:['a@example.org']}),row(2,'Медицинский центр'),row(3,'Стоматология',{rating:4.9,branch_scope:'city',branches_exact:true,branches_min:5})]),job('b','2026-10-01T09:00:00Z',[row(1,'Стоматология'),row(4,'Мебельный магазин',{rating:3,telegram:['https://t.me/testonly']})])];
const all=p.historyCompanies(jobs);
assert.equal(all.length,4);
assert.deepEqual(p.historyNicheCounts(all,{}).map(n=>[n.query,n.count]),[['Стоматология',2],['Мебельный магазин',1],['Медицинский центр',1]]);
assert.deepEqual(p.historyNicheCounts(all,{rating_enabled:true,rating_min:4.5,rating_max:5}).map(n=>[n.query,n.count]),[['Стоматология',1]]);
assert.equal(p.historyNicheCounts(all,{niches:[]}).length,3);
assert.equal(all.filter(e=>p.historyMatches(e,{niches:['Стоматология','Мебельный магазин']})).length,3);
assert.equal(all.filter(e=>p.historyMatches(e,{niches:['Стоматология'],queries:['клиника']})).length,2);
assert.equal(all.filter(e=>p.historyMatches(e,{date_from:'2026-11-02',date_to:'2026-11-02'})).length,3);
const old=p.historyCompanies(jobs,{date_to:'2026-10-01'});
assert.equal(old.length,2);assert.equal(old.find(e=>e.row.org_id==='1').jobId,'b'.repeat(32));
assert.equal(all.filter(e=>p.historyMatches(e,{date_from:'2026-12-01',date_to:'2026-10-01'})).length,0);
assert.equal(p.sortHistory(all,{sort_by:'contacts',sort_dir:'desc'})[0].row.org_id,'1');
assert.equal(p.sortHistory(all,{sort_by:'branches',sort_dir:'desc'})[0].row.org_id,'3');
assert.equal(p.sortHistory(all,{sort_by:'rating',sort_dir:'asc'})[0].row.org_id,'4');
assert.equal(p.sortHistory(all,{sort_by:'date',sort_dir:'asc'})[0].row.org_id,'4');
assert.equal(p.historyContactCount(row(6,'X',{phones:['+7 (999) 000-00-01','+79990000001'],emails:['a@example.org','a@example.org'],telegram:['javascript:evil']})),2);
assert.equal(p.jobStats({progress:{reviewed:30,elapsed_seconds:60},status:'completed'}).rate,30);
const repairs=p.historyCompanies([job('c','2026-11-02T09:00:00Z',[
 row(10,'Ремонт бытовой техники, ремонт кофемашин, ремонт аудиотехники и видеотехники'),
 row(11,'Ремонт бытовой техники, ремонт аудиотехники и видеотехники, компьютерный ремонт и услуги'),
 row(12,'Ремонт телефонов, компьютерный ремонт и услуги'),
 row(13,'Ремонт бытовой техники',{categories:[{name:'Ремонт бытовой техники'}]})])]);
assert.equal(p.historyNicheCounts(repairs).find(n=>n.query==='Ремонт бытовой техники').count,3);
assert.ok(p.historyNicheCounts(repairs).every(n=>!n.query.includes(',')));
assert.equal(repairs.filter(e=>p.historyMatches(e,{niches:['Ремонт бытовой техники']})).length,3);
assert.equal(repairs.filter(e=>p.historyMatches(e,{niches:['Ремонт телефонов']})).length,1);
assert.equal(repairs.filter(e=>p.historyMatches(e,{queries:['ремнот техники']})).length,3);
assert.deepEqual(p.historyNiches({row:row(14,''),query:'Стоматология'}),[]);
// Empty upper bounds are unlimited; explicit saved limits stay explicit.
assert.equal(p.defaults.rating_max,null);assert.equal(p.defaults.reviews_max,null);
assert.equal(p.historyFilterDefaults.rating_max,null);assert.equal(p.historyFilterDefaults.reviews_max,null);
assert.equal(p.buildSettings({queries:[]}).rating_max,5);assert.equal(p.buildSettings({queries:[]}).reviews_max,1e9);
assert.equal(p.fromJobSettings({rating_max:4.3,reviews_max:20}).rating_max,4.3);
assert.equal(p.historyMatches({row:row(99,'X',{rating:4.9,reviews:4000})},{rating_enabled:true,reviews_enabled:true}),true);
console.log('history workspace: facets, OR niches, dates-before-dedup, 5 sorts, direction, contacts, per-minute rate OK');
