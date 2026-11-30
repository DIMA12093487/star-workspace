'use strict';
const assert=require('node:assert/strict');
const ui=require('./web/simple-parser.js');
const raw={query:'TESTONLY',city:'Москва',rating_enabled:false,reviews_enabled:true,rating_min:4,rating_max:2,reviews_min:10,reviews_max:20,site_enabled:true,telegram_required:true,whatsapp_required:true,email_required:true};
const s=ui.buildSettings(raw);
assert.equal(s.rating_enabled,false); assert.equal(s.reviews_max_enabled,true); assert.equal(s.weak_match,'all');assert.equal(s.site_mode,'with');assert.equal(s.until_target,true);assert.equal(s.budget_seconds,600);
assert.equal(s.ranges_mode,true);assert.equal(s.telegram_required,true);assert.equal(s.whatsapp_required,true);assert.equal(s.email_required,true);
assert.throws(()=>ui.buildSettings({...raw,reviews_min:21}));
assert.equal(ui.buildSettings({...raw,reviews_enabled:false}).reviews_min,10);
for(const old of [{weak_enabled:false,rating_max:3.2,reviews_max:12},{rating_enabled:false,reviews_max_enabled:false,site_mode:'any'}]){const migrated=ui.fromJobSettings(old);assert.equal(migrated.rating_enabled,false);assert.equal(migrated.reviews_enabled,false);assert.equal(migrated.site_enabled,false);}
assert.equal(ui.fromJobSettings({weak_enabled:true,rating_max:3.2,reviews_max:12}).rating_max,3.2);
assert.equal(ui.fromJobSettings({weak_enabled:true,rating_max:3.2,reviews_max:12}).reviews_enabled,true);
const memory={getItem:()=>JSON.stringify({weak_enabled:false,rating_min:1.2,rating_max:3.2,reviews_min:8,reviews_max:12,site_enabled:true,site_mode:'any'} )};
const d=ui.loadDraft(memory);assert.equal(d.rating_enabled,false);assert.equal(d.reviews_enabled,false);assert.equal(d.site_enabled,false);assert.equal(d.rating_min,1.2);assert.equal(d.reviews_min,8);
const legacy=ui.fromJobSettings({rating_enabled:false,reviews_enabled:true,reviews_min:8,reviews_max_enabled:false,reviews_max:12});assert.equal(legacy.reviews_max,1e9);assert.equal(legacy._legacy_bounds.reviews_max,12);
const legacyUpper=ui.fromJobSettings({weak_enabled:true,reviews_enabled:false,reviews_min:8,reviews_max:12});assert.equal(legacyUpper.reviews_min,0);assert.equal(legacyUpper._legacy_bounds.reviews_min,8);
console.log('PASS unified ranges/request/migration');
