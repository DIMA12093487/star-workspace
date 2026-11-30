const {test}=require('node:test');const assert=require('node:assert/strict');
const ui=require('./web/simple-parser.js');
test('history restores the shown settings without enabling hidden filters',()=>{
 assert.equal(typeof ui.fromJobSettings,'function');
 const s={query:'стоматологии',city:'Москва',limit:10,rating_enabled:false,rating_max:4.2,reviews_enabled:false,reviews_min:40,branches_enabled:false,branches_min:4,site_enabled:false,site_mode:'without',hide_networks:false,phone_required:false};
 const restored=ui.fromJobSettings(s);assert.equal(restored.query,s.query);assert.equal(restored.limit,10);assert.equal(restored.weak_enabled,false);assert.equal(restored.rating_max,4.2);assert.equal(restored.branches_enabled,false);assert.equal(restored.reviews_enabled,false);assert.equal(restored.site_enabled,false);
 const original={...ui.defaults,query:'автосервисы',city:'Москва',weak_enabled:false,rating_min:4,rating_max:3,reviews_max:7};
 const roundtrip=ui.fromJobSettings(ui.buildSettings(original));assert.equal(roundtrip.weak_enabled,false);assert.equal(roundtrip.rating_min,4);assert.equal(roundtrip.rating_max,3);assert.equal(roundtrip.reviews_max,7);
 const enabled={...ui.defaults,query:'автосервисы',weak_enabled:true,weak_match:'any',rating_max:4.1,reviews_max:12};
 const recovered=ui.fromJobSettings(ui.buildSettings(enabled));assert.equal(recovered.weak_enabled,true);assert.equal(recovered.weak_match,'any');assert.equal(recovered.reviews_max,12);
});
