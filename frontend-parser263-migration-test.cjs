const test=require('node:test');const assert=require('node:assert/strict');const ui=require('./web/simple-parser.js');
test('legacy any-site and inactive review ceiling do not become new mandatory filters',()=>{
 const old=ui.fromJobSettings({site_enabled:true,site_mode:'any',reviews_enabled:true,reviews_min:4,reviews_max_enabled:false,reviews_max:7});
 assert.equal(old.site_enabled,false);assert.equal(old.reviews_max,1e9);assert.equal(old._legacy_bounds.reviews_max,7);
 const draft=ui.fromJobSettings({_coverage_version:3,site_enabled:true,site_mode:'any',reviews_enabled:true,reviews_max:7});assert.equal(draft.site_enabled,true);assert.equal(draft.reviews_max,7);
});
