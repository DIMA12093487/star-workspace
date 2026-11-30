const {test}=require('node:test'),assert=require('node:assert/strict'),ui=require('./web/simple-parser.js');
const entry=(row={})=>({row:{key:'org:1',city:'Москва',address:'Москва, ул. Ленина, 1',category:'Стоматология',rating:4.2,reviews:12,site_present:false,phones:['+79991234567'],telegram:['https://t.me/example'],emails:[],...row},query:'Мебель',city:'Москва'});
test('every contact channel and range respects known facts and disabled thresholds',()=>{
 for(const channel of ['telegram','whatsapp','vk','email']){const field=channel==='email'?'emails':channel,value=channel==='email'?'a@example.com':channel==='telegram'?'https://t.me/example':channel==='vk'?'https://vk.com/example':'https://wa.me/79991234567';assert(ui.historyMatches(entry({[field]:[value]}),{[channel+'_required']:true}));assert(!ui.historyMatches(entry({[field]:[]}),{[channel+'_required']:true}));}
 for(const [kind,field,value]of [['rating','rating',4.2],['reviews','reviews',12]]){assert(!ui.historyMatches(entry({[field]:value}),{[kind+'_enabled']:true,[kind+'_min']:value+1,[kind+'_max']:value+2}));assert(ui.historyMatches(entry({[field]:null}),{[kind+'_enabled']:false,[kind+'_min']:999,[kind+'_max']:0}));}
 assert(!ui.historyMatches(entry({branches_min:8,branch_scope:'unknown'}),{branches_enabled:true}));assert(!ui.historyMatches(entry(),{rating_enabled:true,rating_min:NaN}));
});
test('controller prunes hidden selection permanently and reevaluates polled point facts without writes',async()=>{
 const job={id:'a'.repeat(32),status:'running',results:[entry().row,{...entry().row,key:'org:2',rating:4.9}]},before=JSON.stringify(job);let requests=[];
 const c=ui.createController({fetch:async(url,options)=>{requests.push(options.method);return {ok:true,text:async()=>JSON.stringify(url==='/api/jobs'?[job]:job)}}});
 await c.load();c.setAllSelected(true);assert.equal(c.state.selection.length,2);c.setHistoryFilters({rating_enabled:true,rating_max:4.3});assert.equal(c.state.selection.length,1);c.setHistoryFilters({});assert.equal(c.state.selection.length,1);assert.equal(JSON.stringify(job),before);
 c.setHistoryFilters({rating_enabled:true,rating_max:4.3});job.results[0].rating=4.9;await c.poll();assert.equal(c.visibleHistory().length,0);assert.equal(c.state.selection.length,0);assert(requests.every(v=>v==='GET'));
});
test('history eligibility uses own point facts, defaults off, not source query',()=>{
 assert.equal(typeof ui.historyMatches,'function');
 const matches=(r,f)=>ui.historyMatches(entry(r),{...ui.historyFilterDefaults,...f});
 assert(matches({rating:null,reviews:null},{}));
 assert(matches({}, {rating_enabled:true,rating_min:4,rating_max:4.2}));
 assert(!matches({}, {rating_enabled:true,rating_max:4.1}));
 for(const rating of [null,0,undefined])assert(!matches({rating},{rating_enabled:true,include_unrated:true}));
 assert(matches({}, {queries:['стоматология']}));assert(!matches({}, {queries:['мебель']}));assert(!matches({category:''}, {queries:['мебель']}));
 assert(matches({address:'Московская область, Химки, ул. 1'}, {city:'Москва'}));assert(!matches({address:'Тверь, Московская улица, 1'},{city:'Москва'}));
 assert(!matches({city:'Москва',address:''},{city:'Москва'}));
 assert(matches({}, {reviews_enabled:true,reviews_min:12,reviews_max:12}));assert(!matches({reviews:null},{reviews_enabled:true}));assert(!matches({rating:0,reviews:0},{reviews_enabled:true}));
 assert(matches({}, {site_enabled:true}));assert(!matches({site_present:null},{site_enabled:true}));assert(!matches({site:'https://example.com'},{site_enabled:true}));
 assert(matches({}, {phone_required:true,telegram_required:true,email_required:true,message_match:'any'}));assert(!matches({}, {telegram_required:true,email_required:true,message_match:'all'}));assert(!matches({phones:[]},{phone_required:true,telegram_required:true}));
 assert(matches({chain_id:'c',branch_scope:'city',branches_min:4,branches_exact:false},{branches_enabled:true,branches_min:3}));assert(!matches({chain_id:'c',branch_scope:'city',branches_min:4,branches_exact:false},{branches_enabled:true,branches_min:3,branches_max:10}));assert(matches({chain_id:'c',branch_scope:'city',branches_min:4,branches_exact:true},{branches_enabled:true,branches_min:3,branches_max:10}));
});
