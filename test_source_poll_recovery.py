"""TESTONLY source-scoped transient polling error recovery; no provider network."""
import subprocess,unittest
from pathlib import Path
class SourcePollRecovery(unittest.TestCase):
    def test_success_clears_only_recovered_sources_error(self):
        code=r'''
const assert=require('node:assert/strict'),ui=require('./web/simple-parser.js');
const jobs=['maps','google_maps'].map((kind,i)=>({id:(i?'b':'a').repeat(32),kind,status:'running',results:[],settings:{limit:10},summary:{},progress:{shortlisted:0}}));
const failing={maps:true,google_maps:true},reply=data=>({ok:true,text:async()=>JSON.stringify(data)});
(async()=>{
 const app=ui.createController({fetch:async url=>{
   if(url==='/api/jobs')return reply(jobs);
   const job=jobs.find(j=>url.endsWith(j.id));
   if(failing[job.kind])throw new Error('temporary '+job.kind);
   return reply({...job,progress:{shortlisted:4}});
 }});
 app.setSource('maps');await app.load();await app.poll();
 assert.equal(app.state.error,'temporary maps');assert.equal(app.state.sourceErrors.google_maps,'temporary google_maps');
 failing.maps=false;await app.poll();
 assert.equal(app.state.jobs.find(j=>j.kind==='maps').progress.shortlisted,4);
 assert.equal(app.state.error,'','successful current-source poll must clear stale error');
 assert.equal(app.state.sourceErrors.maps,'');
 assert.equal(app.state.sourceErrors.google_maps,'temporary google_maps','failed other source must retain error');
 app.setSource('google_maps');assert.equal(app.state.error,'temporary google_maps');
 failing.google_maps=false;await app.poll();assert.equal(app.state.error,'');assert.equal(app.state.sourceErrors.google_maps,'');
})().catch(e=>{console.error(e);process.exit(1)});
'''
        out=subprocess.run(['node','-e',code],cwd=Path(__file__).resolve().parent,capture_output=True,text=True,encoding='utf8',timeout=15)
        self.assertEqual(out.returncode,0,out.stdout+out.stderr)
if __name__=='__main__':unittest.main()
