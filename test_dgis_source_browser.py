"""Staged UI/controller contracts in Node; no browser launch or real requests."""
import subprocess
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent

class DgisStagedUI(unittest.TestCase):
    def test_third_source_history_stats_control_selection_export_and_start(self):
        script=r'''
const assert=require('node:assert/strict');
const ui=require('./.staging/dgis-source/web/simple-parser.js');
(async()=>{
const id='c'.repeat(32),row={key:'2gis:123',source:'2gis',firm_id:'123',name:'TESTONLY Hoff',address:'Москва',rating:4.5,reviews:629,ratings_count:841,maps_url:'https://2gis.ru/moscow/firm/123'};
const job={id,kind:'dgis',status:'cancelled',created_at:'2026-11-01T10:00:00Z',results:[row],settings:{city:'Москва',query:'мебель',queries:['мебель'],limit:2,ranges_mode:true,until_target:true,finish_target:true},progress:{reviewed:4,accepted:1,elapsed_seconds:120},summary:{reason:'cancelled'}};
const posts=[];let jobs=[job,{...job,id:'a'.repeat(32),kind:'maps',results:[{...row,key:'org:123',name:'TESTONLY Yandex'}]}];
const app=ui.createController({fetch:async(url,opt)=>{
 if(opt.method==='POST')posts.push([url,JSON.parse(opt.body)]);
 let data;if(url==='/api/exports/selected')return {ok:true,blob:async()=>new Blob(['TESTONLY']),headers:{get:()=>''}};
 else if(url==='/api/jobs'&&opt.method==='POST')data={...job,id:'d'.repeat(32),kind:JSON.parse(opt.body).kind};
 else if(url==='/api/jobs')data=jobs;else data=job;
 return {ok:true,text:async()=>JSON.stringify(data)};
}});
app.setSource('dgis');await app.load();assert.equal(app.state.current?.kind,'dgis');assert.equal(app.visibleHistory().length,1);
assert.equal(ui.branchCountLabel(row),'Найдено 1 · по городу неизвестно');
assert.equal(ui.problemPoints({...row,evidence:[{kind:'2gis_public_detail',url:row.maps_url,checked_at:'2026-11-01T10:00:00Z'}]},{city:'Москва',rating_max:5}).length,1);
assert.equal(ui.problemPoints({...row,reviews:null,evidence:[{kind:'2gis_public_detail',url:row.maps_url,checked_at:'2026-11-01T10:00:00Z'}]},{city:'Москва',rating_max:5}).length,0);
assert.equal(ui.jobStats(job).reviewed,4);assert.equal(ui.jobStats(job).rate,2);
assert.equal(ui.canResume(job),true);assert.equal(ui.canResume({...job,status:'blocked',summary:{reason:'source_blocked'}}),false);
assert.equal(ui.canResume({...job,status:'failed',summary:{reason:'source_unavailable',source_retryable:true}}),true);
assert.equal(ui.runControl(app.state,true).mode,'resume');
app.setAllSelected(true);assert.deepEqual(app.state.selection,[{job_id:id,key:'2gis:123'}]);
await app.exportSelected('json');assert.deepEqual(posts.pop(),['/api/exports/selected',{format:'json',selection:[{job_id:id,key:'2gis:123'}]}]);
await app.resume();assert.equal(posts.pop()[0],'/api/jobs/'+id+'/resume');
app.setSource('maps');assert.equal(app.state.current.kind,'maps');assert.equal(app.state.selection.length,0);app.setSource('dgis');
const result=await app.start({query:'мебель',city:'Москва',limit:2,phone_required:true,branches_enabled:true,branches_min:3},'dgis');
assert.equal(result?.kind,'dgis');const payload=posts.pop()[1];assert.equal(payload.kind,'dgis');assert.equal(payload.settings.phone_required,true);assert.equal(payload.settings.branches_min,3);
console.log('staged 2GIS controller contracts passed');
})().catch(e=>{console.error(e);process.exit(1)});
'''
        result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True,text=True,encoding='utf8')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_staged_markup_has_honest_access_notice_and_keeps_leads_bundle(self):
        staged=ROOT/'.staging/dgis-source/web'
        html=(staged/'simple-parser.html').read_text(encoding='utf8')
        js=(staged/'simple-parser.js').read_text(encoding='utf8')
        self.assertIn('id="dgis-source-status"',html)
        self.assertIn('Эксперимент',html)
        self.assertIn("['yandex','google','2gis'].includes(provider)",js)
        self.assertIn("provider==='2gis'?'dgis'",js)
        original=(ROOT/'web/simple-parser.js').read_text(encoding='utf8')
        # The current published leads extension is retained verbatim.
        self.assertEqual(js[js.index('\n',js.index('})(typeof')):] if '})(typeof' in js else js[-5000:],original[original.index('\n',original.index('})(typeof')):] if '})(typeof' in original else original[-5000:])

if __name__=='__main__':unittest.main()
