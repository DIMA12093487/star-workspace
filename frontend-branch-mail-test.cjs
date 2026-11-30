const {test}=require('node:test');const assert=require('node:assert/strict');const ui=require('./web/simple-parser.js');
test('branch quantity distinguishes a confirmed city minimum, exact value and unknown',()=>{
 const base={chain_id:'TESTONLY-chain',branch_scope:'city',branches_min:6,branches_exact:false};
 assert.equal(ui.branchCountLabel(base),'≥6');assert.equal(ui.branchCountLabel({...base,branches_exact:true}),'6');
 for(const item of [{},{branches_min:1},{...base,branches_min:null},{...base,branches_min:'6'},{...base,branches_min:0},{...base,branches_min:Infinity},{...base,branch_scope:'unknown'}])assert.equal(ui.branchCountLabel(item),'—');
});
const b=(id,rating=3.5,extra={})=>({org_id:String(id),chain_id:'TESTONLY-chain',address:'Москва, Тестовая улица, '+id,rating,reviews:4,status:'open',source_url:'https://yandex.ru/maps/213/moscow/search/TESTONLY/',maps_url:'https://yandex.ru/maps/org/testonly/'+id+'/',checked_at:'2026-10-22T00:00:00Z',...extra});
test('problem points use actual sourced active branches, handle float32 3.9 and exclude unrated or unrelated data',()=>{
 const weak=b(101,3.9000000953674316),rows=[weak,{...weak},b(102,4),b(103,0,{reviews:0}),b(104,null),b(105,3,{status:'closed'}),b(106,3,{chain_id:'other'}),b(107,3,{address:'Химки, Тестовая улица, 1'}),b(108,3,{maps_url:'https://example.com/not-yandex'}),b(109,3,{source_url:null})];
 const record={chain_id:'TESTONLY-chain',city:'Москва',branch_evidence:rows},before=JSON.stringify(record);
 assert.deepEqual(ui.problemPoints(record).map(p=>p.org_id),['101']);assert.equal(JSON.stringify(record),before);
 assert.deepEqual(ui.problemPoints({city:'Москва'}),[]);
});
