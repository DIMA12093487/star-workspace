'use strict';
const assert=require('node:assert/strict');
const test=require('node:test');
test('curated catalog has exactly 100 unique labels and queries with eight strong initial hypotheses',()=>{
 assert.equal(ui.nicheCatalog.length,100);assert.equal(new Set(ui.nicheCatalog.map(n=>n.query)).size,100);assert.equal(new Set(ui.nicheCatalog.map(n=>n.label)).size,100);
 assert.deepEqual(ui.nicheCatalog.slice(0,8).map(n=>n.query),['стоматология','косметология','медицинский центр','автосервис','кузовной ремонт','детейлинг','кухни на заказ','окна и двери']);
 assert.equal(ui.fromJobSettings({site_enabled:true}).site_enabled,true);
});
const ui=require('./web/simple-parser.js');
test('26.3 single automatic search ignores obsolete mode flags',()=>{
 const s=ui.buildSettings({query:'стоматология',city:'Москва',until_target:false,smart_search:false,ranges_mode:false,hide_networks:true,budget_seconds:10,discovery_passes:1});
 for(const key of ['until_target','smart_search','ranges_mode'])assert.equal(s[key],true);
 assert.equal(s.hide_networks,false);assert.equal(s.budget_seconds,600);assert.equal(s.discovery_passes,6);
});
test('nullable branch range and arbitrary goal retain bounds and reject reversed enabled range',()=>{
 const raw={query:'тест',city:'Москва',limit:263,branches_enabled:true,branches_min:2,branches_max:9};
 assert.equal(ui.defaults.branches_min,1);assert.equal(ui.defaults.branches_max,null);
 assert.equal(ui.buildSettings(raw).limit,263);assert.equal(ui.buildSettings({...raw,limit:10000}).limit,10000);
 assert.equal(ui.buildSettings({...raw,branches_max:null}).branches_max,null);
 assert.throws(()=>ui.buildSettings({...raw,branches_min:10}),/филиал/i);
 assert.equal(ui.buildSettings({...raw,branches_enabled:false,branches_min:10}).branches_max,9);
 for(const n of [0,10001,1.5])assert.throws(()=>ui.buildSettings({...raw,branches_max:n}));
});
test('draft and history ignore obsolete modes without weakening stored ranges',()=>{
 const raw={query:'тест',city:'Москва',rating_min:2,rating_max:3,reviews_min:4,reviews_max:7,reviews_enabled:true,reviews_max_enabled:false,branches_min:3,branches_max:6,until_target:false,smart_search:false,hide_networks:true,budget_seconds:10,discovery_passes:1};
 const s=ui.fromJobSettings(raw);assert.equal(s.reviews_min,4);assert.equal(s.reviews_max,1e9);assert.equal(s._legacy_bounds.reviews_max,7);assert.equal(s.branches_max,6);
 const explicit=ui.fromJobSettings({...raw,ranges_mode:true});assert.equal(explicit.reviews_max,7);assert.equal(explicit.reviews_min,4);
 for(const k of ['until_target','smart_search'])assert.equal(s[k],true);assert.equal(s.hide_networks,false);assert.equal(s.budget_seconds,600);assert.equal(s.discovery_passes,6);
});
