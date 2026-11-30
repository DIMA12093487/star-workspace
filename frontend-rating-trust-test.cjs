const test=require('node:test');const assert=require('node:assert/strict');const ui=require('./web/simple-parser.js');
test('zero placeholder never displayed as a genuine numeric rating',()=>{assert.equal(ui.ratingLabel(0),'не проверен');assert.equal(ui.ratingLabel(3.8),'3,8');assert.equal(ui.ratingLabel(5),'5');});
