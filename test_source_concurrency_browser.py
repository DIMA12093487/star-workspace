"""Bounded isolated UI fixtures. No runtime DB or provider network."""
import json
import subprocess
import threading
import time
import unittest
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
SCRATCH = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')

class SourceConcurrency(unittest.TestCase):
    def test_controller_independent_sources_and_ordering(self):
        script = r'''
const assert=require('node:assert/strict'),ui=require('./web/simple-parser.js');
const kinds=['maps','google_maps','dgis'];const jobs=kinds.map((kind,i)=>({id:String.fromCharCode(97+i).repeat(32),kind,status:'running',results:[],settings:{limit:10},summary:{}}));
const reply=data=>({ok:true,text:async()=>JSON.stringify(data)});
(async()=>{
let pendingStart,stale,delay=false;const posts=[];
const app=ui.createController({fetch:async(url,opt)=>{
if(opt.method==='POST'){posts.push(url);if(url==='/api/jobs')return new Promise(r=>pendingStart=()=>r(reply(jobs[1])));return reply({...jobs.find(j=>url.includes(j.id)),status:'stopping'});}
if(url==='/api/jobs')return reply([jobs[0]]);
if(delay&&url.includes(jobs[0].id))return new Promise(r=>stale=()=>r(reply(jobs[0])));
return reply(jobs.find(j=>url.includes(j.id)));
}});
app.setSource('maps');await app.load();app.setSource('google_maps');
assert.equal(ui.runControl(app.state).disabled,true,'another source must not supply stop target');
const starting=app.start({city:'Москва'},'google_maps');await Promise.resolve();assert.ok(pendingStart,'other running source must not block start');
app.setSource('dgis');assert.equal(app.state.busy,false,'pending is source-specific');pendingStart();await starting;
assert.equal(app.state.current,null,'late start must not select another source');app.setSource('google_maps');assert.equal(app.state.current.id,jobs[1].id);
app.setSource('maps');delay=true;const polling=app.poll();await Promise.resolve();await app.cancel(jobs[0].id);stale();await polling;
assert.equal(app.state.jobs.find(j=>j.id===jobs[0].id).status,'stopping','stale poll cannot undo stop');
assert.equal(app.state.jobs.find(j=>j.id===jobs[1].id).status,'running');
assert.equal(posts.filter(p=>p.endsWith('/cancel')).length,1);
app.setSource('dgis');app.state.manual.busy=true;app.setSource('google_maps');assert.equal(ui.runControl(app.state).disabled,false,'DGIS manual busy must not block Google stop');
console.log('independent controller contracts passed');
const older={...jobs[0],id:'d'.repeat(32),status:'partial',summary:{reason:'collection_budget'}};
const newest={...older,id:'e'.repeat(32)};const calls=[];
const choices=ui.createController({fetch:async(url,opt)=>{if(opt.method==='POST'){calls.push(url);return reply({...older,status:'running'});}return reply(url==='/api/jobs'?[newest,older,jobs[1]]:url.includes(older.id)?older:newest);}});
choices.setSource('maps');await choices.load();assert.equal(choices.state.current.id,newest.id,'restore newest in source, preserving API order');
await choices.selectJob(older.id);choices.setSource('google_maps');choices.setSource('maps');assert.equal(choices.state.current.id,older.id,'remember source selection');
await choices.resume();assert.deepEqual(calls,['/api/jobs/'+older.id+'/resume'],'resume selected ID with another source running');
assert.equal(choices.state.jobs.find(j=>j.id===jobs[1].id).status,'running');
const otherActive={...jobs[0]};assert.equal(ui.runControl({...choices.state,current:newest,jobs:[newest,otherActive]}).disabled,true,'same-source active blocks resume of a different selected job');
let finished=false;const terminal=ui.createController({fetch:async(url,opt)=>reply(url==='/api/jobs'?[{...older,status:'completed'},jobs[0]]:{...jobs[0],status:(finished||opt.method==='POST')?'cancelled':'running'})});
terminal.setSource('maps');await terminal.load();await terminal.cancel();assert.equal(terminal.state.current.status,'stopping','keep stop row until terminal GET');finished=true;await terminal.poll();assert.equal(terminal.state.current.status,'cancelled');
let slow=false,releaseList;const ordering=ui.createController({fetch:async url=>url==='/api/jobs'?(slow?new Promise(r=>releaseList=()=>r(reply([jobs[0]]))):reply([jobs[0]])):reply({...jobs[0],status:'completed'})});
ordering.setSource('maps');await ordering.load();slow=true;const oldList=ordering.load();await ordering.poll();releaseList();await oldList;assert.equal(ordering.state.current.status,'completed','late list cannot undo newer poll');
})().catch(e=>{console.error(e);process.exit(1)});
'''
        result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True,text=True,encoding='utf8',timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_three_source_workspace_progress(self):
        jobs=[];posts=[];errors=[];release=threading.Event();delay={'kind':None}
        auth=dict(phase='connected',connected=True)
        manual=dict(phase='idle',busy=False,job_id=None,checked_at=None)
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self,*a,**kw):super().__init__(*a,directory=str(ROOT/'web'),**kw)
            def log_message(self,*a):pass
            def reply(self,data):
                body=json.dumps(data).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):
                if self.path=='/':self.path='/simple-parser.html'
                if not self.path.startswith('/api/'):return super().do_GET()
                if self.path=='/api/jobs':return self.reply(jobs[:])
                if self.path.startswith('/api/jobs/'):
                    return self.reply(next(j for j in jobs if j['id']==self.path.split('/')[3]))
                if self.path=='/api/dgis/manual/status':return self.reply(manual)
                if 'google-maps' in self.path:return self.reply(auth)
                return self.reply(dict(phase='disconnected',connected=False,accounts=[],items=[]))
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))));posts.append((self.path,body))
                if self.path=='/api/jobs':
                    kind=body['kind'];i=['maps','google_maps','dgis'].index(kind)
                    item=dict(id=chr(97+i)*32,kind=kind,status='running',settings=body['settings'],results=[],summary={},progress=dict(shortlisted=i+1,target=10,stage='collecting'))
                    jobs[:]=[j for j in jobs if j['kind']!=kind];jobs.append(item)
                    if delay['kind']==kind:release.wait(5)
                    return self.reply(item)
                item=next(j for j in jobs if j['id']==self.path.split('/')[3]);item['status']='stopping';self.reply(item)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',headless=True)
                try:
                    page=browser.new_page(viewport=dict(width=1440,height=950));page.on('pageerror',lambda e:errors.append(str(e)))
                    origin=f'http://127.0.0.1:{server.server_port}'
                    page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(origin+'/') else r.abort())
                    page.goto(origin+'/simple-parser.html');page.locator('#city').fill('Москва')
                    def source(name):
                        page.locator('#sources-toggle').click();page.locator('#provider-'+name).click()
                    page.locator('#start').click();page.locator('#source-progress [data-job-id]').wait_for()
                    source('google');delay['kind']='google_maps';page.locator('#start').click()
                    page.wait_for_timeout(150);source('2gis');self.assertTrue(page.locator('#start').is_enabled());release.set()
                    page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===2")
                    page.locator('#start').click();page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===3")
                    self.assertEqual(len(posts),3)
                    for name,accepted in [('yandex',1),('google',2),('2gis',3)]:
                        source(name)
                        self.assertIn(f'Найдено {accepted} из 10',page.locator('#progress-label').inner_text())
                    page.locator('#view-history').click()
                    page.locator('#tools-toggle').click();page.locator('#open-mailings').click();page.wait_for_url('**/#/mailings*')
                    page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===3");self.assertEqual(len(posts),3)
                    page.locator('#connections-toggle').click();page.locator('#telegram-account-connect').click();page.wait_for_url('**/#/connections?provider=telegram')
                    page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===3");self.assertEqual(len(posts),3)
                    source('2gis');page.wait_for_url(origin+'/')
                    page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===3");self.assertEqual(len(posts),3)
                    page.reload();page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===3")
                    for width in [320,390,1440]:
                        page.set_viewport_size(dict(width=width,height=950));page.locator('#source-progress').scroll_into_view_if_needed()
                        self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
                        self.assertTrue(page.locator('#source-progress').evaluate('e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight}'))
                        if width==1440:
                            page.locator('#sources-toggle').click()
                            self.assertTrue(page.locator('#source-progress').evaluate('e=>document.querySelector(".sidebar-scroll").getBoundingClientRect().bottom<=e.getBoundingClientRect().top+1'))
                        page.screenshot(path=str(SCRATCH/f'source-progress-{width}.png'),full_page=True)
                        if width==1440:page.locator('#sources-toggle').click()
                    page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
                    target='b'*32;row=page.locator(f'#source-progress [data-job-id="{target}"]');row.locator('button').focus();page.keyboard.press('Enter')
                    page.wait_for_function("() => document.querySelector('#source-progress [data-job-id=\"'+'b'.repeat(32)+'\"] button').disabled")
                    self.assertEqual(posts[-1],('/api/jobs/'+target+'/cancel',{}));self.assertEqual(len(posts),4)
                    self.assertIn('Останавливаем',row.inner_text());self.assertEqual(page.locator('#source-progress [data-job-id]').count(),3)
                    jobs[1]['status']='cancelled';page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===2")
                    self.assertEqual([j['status'] for j in jobs],['running','cancelled','running']);self.assertEqual(errors,[])
                    # Manual verification and Google login gates are source-local.
                    jobs[0]['status']='cancelled';jobs[1]['summary']={'reason':'cancelled'};jobs[2].update(status='failed',summary=dict(reason='source_blocked'))
                    manual.update(phase='waiting',busy=True,job_id='c'*32)
                    auth.update(phase='waiting',connected=False)
                    source('2gis');page.reload();page.locator('#dgis-manual-confirm').wait_for(state='visible')
                    self.assertTrue(page.locator('#start').is_disabled());self.assertEqual(len(posts),4)
                    source('google');self.assertTrue(page.locator('#start').is_disabled());self.assertTrue(page.locator('#stop').is_disabled())
                    source('yandex');self.assertTrue(page.locator('#start').is_enabled())
                    page.locator('#start').click();page.wait_for_function("() => document.querySelectorAll('#source-progress [data-job-id]').length===1")
                    self.assertEqual(posts[-1][1]['kind'],'maps');self.assertEqual(len(posts),5)
                    self.assertEqual(errors,[])
                    print('SCREENSHOTS',*[str(SCRATCH/f'source-progress-{w}.png') for w in [320,390,1440]])
                finally:browser.close()
        finally:release.set();server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main(verbosity=2)
