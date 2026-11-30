// TESTONLY isolated records; no network or operational results.
const {test}=require('node:test');const a=require('node:assert/strict');const ui=require('./web/app.js');
require('node:test').test('reviews switch retains minimum',()=>{const ui=require('./web/app.js');const a=require('node:assert/strict');a.equal(ui.filterRecords([{reviews:null}],{reviews_enabled:false,reviews_min:100}).length,1);a.equal(ui.filterRecords([{reviews:null}],{reviews_enabled:true,reviews_min:100}).length,0);});
require('node:test').test('branches switch ignores unproven count when off',()=>{const ui=require('./web/app.js');const a=require('node:assert/strict');a.equal(ui.filterRecords([{}],{branches_enabled:false,branches_min:4}).length,1);a.equal(ui.filterRecords([{}],{branches_enabled:true,branches_min:4}).length,0);});
require('node:test').test('site switch preserves both modes',()=>{const ui=require('./web/app.js');const a=require('node:assert/strict');for(const [site_mode,row] of [['with',{}],['without',{site:'https://testonly.example/'}]]){a.equal(ui.filterRecords([row],{site_enabled:false,site_mode}).length,1);a.equal(ui.filterRecords([row],{site_enabled:true,site_mode}).length,0);}});

const fs=require('node:fs'),path=require('node:path');
const harnessSource=fs.readFileSync(path.join(__dirname,'frontend-dom-test.cjs'),'utf8').split('function harness(){')[1].split("test('base navigation")[0];
const harness=new Function('require','assert','fs','path','__dirname','flush','return function harness(){'+harnessSource)(require,a,fs,path,__dirname,()=>new Promise(r=>setImmediate(r)));
const flush=()=>new Promise(r=>setImmediate(r));
test('controller allows reversed bounds only with rating disabled',async()=>{
 for(const flag of [{rating_enabled:false},{rating_enabled:true},{}]){
  const calls=[];const c=ui.createController({fetch:async(url,o)=>{calls.push(JSON.parse(o.body));return {ok:true,json:async()=>({id:'TESTONLY',status:'partial',results:[]})};}});
  await c.start({...ui.defaults,rating_min:4,rating_max:3,...flag,rating_enabled:flag.rating_enabled});
  a.equal(calls.length,flag.rating_enabled===false?1:0);
  if(flag.rating_enabled===false){a.equal(calls[0].settings.rating_min,4);a.equal(calls[0].settings.rating_max,3);a.equal(c.state.error,'');}else a.match(c.state.error,/Рейтинг/);
 }
});
test('controller rejects invalid individual rating bounds with either flag',async()=>{
 for(const rating_enabled of [false,true])for(const key of ['rating_min','rating_max'])for(const value of [true,null,'3',-1,6,NaN,Infinity]){
  let calls=0;const c=ui.createController({fetch:async()=>{calls++;return {ok:true,json:async()=>({id:'TESTONLY',status:'partial',results:[]})};}});
  await c.start({...ui.defaults,rating_enabled,[key]:value});a.equal(calls,0,`${rating_enabled} ${key} ${value}`);a.ok(c.state.error);
 }
});
test('mounted disabled reversed bounds survive reload and reject after enabling',async()=>{
 const h=setup({...ui.defaults,rating_enabled:false,rating_min:4,rating_max:3});await flush();
 a.equal(Number(h.nodes.get('filter-rating').value),4);a.equal(Number(h.nodes.get('filter-rating-max').value),3);
 await h.nodes.get('search-form').fire('submit');a.equal(h.calls.filter(x=>x.o.method).length,1);
 h.nodes.get('rating-enabled').checked=true;await h.nodes.get('filters').fire('input');await h.nodes.get('search-form').fire('submit');
 a.equal(h.calls.filter(x=>x.o.method).length,1);a.match(h.app.state.error,/Рейтинг/);
});
function setup(saved=null,jobs=[]){const h=harness();const store=new Map(saved?[['repustar.maps.draft.v1',JSON.stringify(saved)]]:[]);h.win.localStorage={getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v)};const calls=[];const fetch=async(url,o={})=>{calls.push({url,o});return {ok:true,json:async()=>o.method?{id:'TESTONLY',status:'partial',settings:JSON.parse(o.body).settings,results:[]}:url==='/api/jobs'?jobs:url.startsWith('/api/jobs/')?jobs.find(j=>j.id===url.split('/').at(-1)):[]};};const app=ui.mount(h.doc,{window:h.win,fetch});return {...h,app,calls,store};}
test('mounted rating switch disables fields, persists values and submits same semantics',async()=>{
 const h=setup();await flush();const $=id=>h.nodes.get(id);
 a.ok($('rating-enabled'),'rating toggle missing');
 $('filter-rating-max').value='4.2';$('rating-enabled').checked=false;await $('filters').fire('input');
 a.equal($('filter-rating').disabled,true);a.equal($('filter-rating-max').disabled,true);
 await $('search-form').fire('submit');const s=JSON.parse(h.calls.find(x=>x.o.method).o.body).settings;a.equal(s.rating_enabled,false);a.equal(s.rating_max,4.2);
 const reload=setup(JSON.parse(h.store.get('repustar.maps.draft.v1')));await flush();a.equal(reload.nodes.get('rating-enabled').checked,false);a.equal(reload.nodes.get('filter-rating-max').value,4.2);
 $('rating-enabled').checked=true;await $('filters').fire('input');a.equal($('filter-rating-max').disabled,false);a.equal(Number($('filter-rating-max').value),4.2);
});


test('mounted reviews switch persists its disabled threshold',async()=>{const h=setup();await flush();const $=id=>h.nodes.get(id);a.ok($('reviews-enabled'),'reviews toggle missing');$('filter-reviews').value='100';$('reviews-enabled').checked=false;await $('filters').fire('input');a.equal($('filter-reviews').disabled,true);await $('search-form').fire('submit');const s=JSON.parse(h.calls.find(x=>x.o.method).o.body).settings;a.equal(s.reviews_enabled,false);a.equal(s.reviews_min,100);const next=setup(s);await flush();a.equal(next.nodes.get('filter-reviews').disabled,true);a.equal(Number(next.nodes.get('filter-reviews').value),100);});
test('mounted branches switch disables retained network minimum',async()=>{const h=setup();await flush();const $=id=>h.nodes.get(id);a.ok($('branches-enabled'),'branches toggle missing');$('branches-min').value='4';$('branches-enabled').checked=false;await $('search-form').fire('input');a.equal($('branches-min').disabled,true);await $('search-form').fire('submit');const s=JSON.parse(h.calls.find(x=>x.o.method).o.body).settings;a.equal(s.branches_enabled,false);a.equal(s.branches_min,4);const next=setup(s);await flush();a.equal(next.nodes.get('branches-min').disabled,true);a.equal(Number(next.nodes.get('branches-min').value),4);});
test('mounted site switch retains mode and shares it between search and view',async()=>{const h=setup();await flush();const $=id=>h.nodes.get(id);a.ok($('site-enabled'),'site toggle missing');$('filter-site').value='with';$('site-enabled').checked=false;await $('filters').fire('input');a.equal($('filter-site').disabled,true);a.equal($('without-site').disabled,true);await $('search-form').fire('submit');const s=JSON.parse(h.calls.find(x=>x.o.method).o.body).settings;a.equal(s.site_enabled,false);a.equal(s.site_mode,'with');const next=setup(s);await flush();a.equal(next.nodes.get('filter-site').disabled,true);a.equal(next.nodes.get('filter-site').value,'with');});
test('mirrored network toggles and website shortcut have one saved search meaning',async()=>{const h=setup();await flush();const $=id=>h.nodes.get(id);$('hide-networks').checked=true;await $('hide-networks').fire('input');a.equal($('filter-networks').checked,true);$('filter-networks').checked=false;await $('filter-networks').fire('input');a.equal($('hide-networks').checked,false);$('without-site').checked=true;await $('without-site').fire('input');a.equal($('filter-site').value,'without');await $('search-form').fire('submit');const s=JSON.parse(h.calls.find(x=>x.o.method).o.body).settings;a.equal(s.hide_networks,false);a.equal(s.site_mode,'without');});
test('reset clears every search filter and preset explicitly enables only its constraints',async()=>{const h=setup();await flush();const $=id=>h.nodes.get(id);$('hide-networks').checked=true;$('filter-phone').checked=true;await $('preset-review-agency').fire('click');a.equal($('rating-enabled').checked,true);a.equal($('branches-enabled').checked,true);await $('reset-filters').fire('click');for(const id of ['rating-enabled','reviews-enabled','branches-enabled','site-enabled','hide-networks','filter-networks','filter-phone'])a.equal($(id).checked,false,id);a.equal($('branches-min').disabled,true);a.equal(Number($('branches-min').value),1);await $('preset-review-agency').fire('click');a.equal($('branches-min').disabled,false);a.equal($('filter-rating-max').disabled,false);a.equal(Number($('filter-rating-max').value),4.2);a.equal(Number($('branches-min').value),4);});
test('history restores flags and retained values without applying current draft constraints',async()=>{const saved={...ui.defaults,rating_enabled:false,rating_max:4.2,branches_enabled:false,branches_min:4,site_enabled:false,site_mode:'with',hide_networks:false};const job={id:'TESTONLY-history',status:'partial',settings:saved,results:[]};const h=setup(null,[job]);await flush();h.nodes.get('history').value=job.id;await h.nodes.get('history').fire('change');a.equal(h.nodes.get('rating-enabled').checked,false);a.equal(h.nodes.get('branches-enabled').checked,false);a.equal(Number(h.nodes.get('branches-min').value),4);a.equal(h.nodes.get('filter-site').value,'with');a.equal(JSON.parse(h.store.get('repustar.maps.draft.v1')).site_enabled,false);});
test('unsafe but present website is not mislabelled absent by local filter',()=>{a.equal(ui.filterRecords([{site:null,site_present:true}],{site_enabled:true,site_mode:'without'}).length,0);a.equal(ui.filterRecords([{site:null,site_present:true}],{site_enabled:false,site_mode:'without'}).length,1);});
test('empty job explanation does not advertise disabled thresholds as restrictions',async()=>{const job={id:'TESTONLY-off',status:'partial',settings:{...ui.defaults,rating_enabled:false,rating_max:4.2,branches_enabled:false,branches_min:4},results:[]};const h=setup(null,[job]);await flush();a.doesNotMatch(h.nodes.get('empty').textContent,/Рейтинг до 4\.2, точек от 4/);});
test('rating switch ignores retained thresholds while legacy callers retain their meaning',()=>{
 const rows=[{rating:5},{rating:null},{rating:4.1}];
 a.equal(ui.filterRecords(rows,{rating_enabled:false,rating_min:4,rating_max:4.2}).length,3);
 a.equal(ui.filterRecords(rows,{rating_enabled:true,rating_min:4,rating_max:4.2}).length,1);
 a.equal(ui.filterRecords(rows,{rating_max:4.2}).length,1);
});
