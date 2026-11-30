"""TEST ONLY: finite loopback HTTP fixtures; never contacts real providers."""
import json
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent
A = 'a' * 32
B = 'b' * 32

def job():
    return dict(id=A, kind='dgis', status='failed', results=[], settings=dict(city='Москва', limit=10), summary=dict(reason='source_blocked'))

class ManualDgis(unittest.TestCase):
    def test_resume_proof_contract(self):
        script = r'''
const assert=require('node:assert/strict'),ui=require('./web/simple-parser.js');
(async()=>{
const id='a'.repeat(32),job={id,kind:'dgis',status:'failed',results:[],settings:{limit:10},summary:{reason:'source_blocked'}};
const proof={phase:'available',busy:false,job_id:id,checked_at:Date.now()/1000};
assert.equal(ui.canResume(job,proof),true);
for(const p of [undefined,{...proof,busy:true},{...proof,job_id:'b'.repeat(32)},{...proof,checked_at:Date.now()/1000-301},{...proof,checked_at:Date.now()/1000+10}])assert.equal(ui.canResume(job,p),false);
assert.equal(ui.canResume({...job,results:Array(10).fill({})},proof),false);
assert.equal(ui.canResume({...job,summary:{reason:'source_unavailable',source_retryable:true}}),false);
assert.equal(ui.canResume({...job,kind:'maps',status:'partial',summary:{reason:'collection_budget'}}),true);
assert.equal(ui.canResume({...job,kind:'google_maps',summary:{reason:'source_unavailable',source_retryable:true}}),true);
assert.deepEqual(ui.buildSettings({queries:[],city:'Москва'}).queries,[]);
const posts=[];let manual={phase:'waiting',busy:true,job_id:id,checked_at:null};
const app=ui.createController({fetch:async(url,opt)=>{if(opt.method==='POST')posts.push([url,JSON.parse(opt.body)]);const data=url==='/api/jobs'?[job]:url.endsWith('/resume')?{...job,status:'running'}:manual;return {ok:true,text:async()=>JSON.stringify(data)};}});
app.setSource('dgis');await app.load();await app.manualStart();assert.deepEqual(posts,[['/api/dgis/manual/start',{job_id:id}]]);
await app.start({city:'Москва'},'dgis');await app.resume();assert.equal(posts.length,1);
manual=proof;await app.manualConfirm();assert.equal(posts.length,2);assert.equal(app.state.current.status,'failed');await app.resume();assert.deepEqual(posts[2],['/api/jobs/'+id+'/resume',{}]);assert.notEqual(app.state.manual.phase,'available');
console.log('manual proof/controller contracts passed');
const pending=[];const other=ui.createController({fetch:async(url,opt)=>{if(url==='/api/jobs')return {ok:true,text:async()=>JSON.stringify([job])};return new Promise(resolve=>pending.push({url,opt,resolve}));}});
other.setSource('dgis');await other.load();const opening=other.manualStart();await other.manualStart();assert.equal(pending.length,1);other.setSource('maps');assert.equal(other.state.manual.busy,true);pending.shift().resolve({ok:true,text:async()=>JSON.stringify(proof)});await opening;assert.notEqual(other.state.manual.phase,'available');assert.equal(other.state.manual.job_id,null);
other.setSource('dgis');await other.load();assert.equal(other.state.manual.busy,true);const reading=other.manualStatus();other.disposeManual();pending.shift().resolve({ok:true,text:async()=>JSON.stringify(proof)});await reading;assert.equal(other.state.manual.job_id,null);assert.equal(other.state.manualActive,false);
const selectedPosts=[];const second={...job,id:'b'.repeat(32)};const selected=ui.createController({fetch:async(url,opt)=>{if(opt.method==='POST')selectedPosts.push(url);const data=url==='/api/jobs'?[job,second]:url==='/api/jobs/'+second.id?second:{phase:'waiting',busy:true,job_id:id,checked_at:null};return {ok:true,text:async()=>JSON.stringify(data)};}});
selected.setSource('dgis');await selected.load();await selected.manualStart();await selected.selectJob(second.id);assert.equal(selected.state.current.id,second.id);assert.equal(selected.state.manual.job_id,null);assert.equal(selected.state.manual.busy,true);await selected.resume();assert.equal(selectedPosts.length,1);
})().catch(e=>{console.error(e);process.exit(1)});
'''
        result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True, encoding='utf8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_shared_shell_explicit_workflow(self):
        posts, reads, errors = [], [], []
        confirm_override = {}
        transition = {'first': True}
        fixture_jobs = [dict(job(),summary={})]
        manual = dict(phase='idle', busy=False, job_id=None, checked_at=None, message='TESTONLY')
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(ROOT/'web'), **kwargs)
            def log_message(self, *args): pass
            def reply(self, data):
                body=json.dumps(data).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):
                if not self.path.startswith('/api/'): return super().do_GET()
                reads.append(self.path)
                self.reply(fixture_jobs if self.path=='/api/jobs' else manual if self.path=='/api/dgis/manual/status' else dict(phase='disconnected',accounts=[]))
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))));posts.append((self.path,body))
                if self.path.endswith('/start'): manual.update(phase='waiting',busy=True,job_id=A,checked_at=None)
                elif self.path.endswith('/confirm'):
                    manual.update(phase='available',busy=False,checked_at=time.time());manual.update(confirm_override)
                    if transition['first']:
                        transition['first']=False;manual.update(phase='failed',busy=True,checked_at=None)
                elif self.path.endswith('/cancel'): manual.update(phase='closing',busy=True,checked_at=None)
                self.reply(dict(job(),status='running') if self.path.endswith('/resume') else manual)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory(prefix='dgis-manual-',dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as temp, sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',headless=True)
                try:
                    page=browser.new_page(viewport=dict(width=390,height=950));page.on('pageerror',lambda e:errors.append(str(e)))
                    origin=f'http://127.0.0.1:{server.server_port}'
                    page.route('**/*',lambda route: route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                    page.goto(origin+'/simple-parser.html')
                    self.assertNotIn('/api/dgis/manual/status',reads)
                    self.assertFalse(page.locator('#dgis-manual-start').is_visible())
                    for width in [320,390,768,1440]:
                        page.set_viewport_size(dict(width=width,height=950))
                        page.locator('#sources-toggle').click();page.locator('#provider-google').click()
                        page.locator('#google-maps-login').wait_for(state='visible')
                        page.screenshot()  # Wait for current font/layout stability.
                        google_slot=page.locator('#google-maps-login').bounding_box()
                        google_toolbar=page.locator('.run-buttons').bounding_box()
                        self.assertFalse(page.locator('#dgis-manual-start').is_visible())
                        page.locator('#sources-toggle').click();page.locator('#provider-2gis').click()
                        page.locator('#dgis-manual-start').wait_for(state='visible');page.wait_for_timeout(300)
                        page.screenshot()
                        self.assertFalse(page.locator('#google-maps-login').is_visible())
                        self.assertEqual(page.locator('#dgis-manual-start').count(),1)
                        self.assertTrue(page.locator('#dgis-manual-start').evaluate("e=>e.parentElement===document.querySelector('#google-maps-login').parentElement&&e.parentElement.classList.contains('run-buttons')"))
                        dgis_slot=page.locator('#dgis-manual-start').bounding_box()
                        dgis_toolbar=page.locator('.run-buttons').bounding_box()
                        self.assertAlmostEqual(dgis_slot['x']-dgis_toolbar['x'],google_slot['x']-google_toolbar['x'],delta=1)
                        self.assertAlmostEqual(dgis_slot['y']-dgis_toolbar['y'],google_slot['y']-google_toolbar['y'],delta=1)
                        self.assertFalse(page.locator('#dgis-manual').is_visible())
                        self.assertFalse(page.locator('#dgis-source-status').is_visible())
                        self.assertEqual(page.locator('#dgis-manual-start').text_content(),'Проверить доступ 2ГИС')
                        self.assertNotIn('экспериментальный источник',page.locator('body').text_content())
                        self.assertNotIn('Пустой список ниш поддерживается',page.locator('body').text_content())
                        if width in [390,1440]:
                            screenshot=Path(f'C:/Users/coolf/AppData/Local/hermes/cache/scratch/dgis-toolbar-idle-{width}.png')
                            page.screenshot(path=str(screenshot),full_page=True);print('SCREENSHOT',screenshot)
                    page.set_viewport_size(dict(width=390,height=950))
                    self.assertEqual(posts,[]);self.assertNotIn('/api/dgis/manual/status',reads)
                    for reason in ['source_unavailable','source_blocked']:
                        fixture_jobs[0]['summary']={'reason':reason}
                        page.reload();page.locator('#dgis-source-status').wait_for(state='visible')
                        self.assertLess(len(page.locator('#dgis-source-status').text_content()),100)
                        self.assertFalse(page.locator('#dgis-manual').is_visible())
                    self.assertEqual(posts,[])
                    page.locator('#dgis-manual-start').click();page.locator('#dgis-manual-confirm').wait_for(state='visible')
                    self.assertEqual(posts,[('/api/dgis/manual/start',dict(job_id=A))]);self.assertTrue(page.locator('#start').is_disabled());self.assertTrue(page.locator('#stop').is_disabled())
                    page.wait_for_timeout(1100);self.assertEqual(len(posts),1)
                    page.evaluate("() => {dispatchEvent(new PageTransitionEvent('pagehide'));dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));}")
                    page.locator('#dgis-manual-confirm').wait_for(state='visible');self.assertEqual(len(posts),1)
                    page.locator('#dgis-manual-confirm').click();page.wait_for_timeout(200)
                    self.assertEqual(posts[-1],('/api/dgis/manual/confirm',{}))
                    self.assertTrue(page.locator('#start').is_disabled())
                    self.assertTrue(page.locator('#dgis-manual-start').is_disabled())
                    before=reads.count('/api/dgis/manual/status');page.wait_for_timeout(1200)
                    self.assertGreater(reads.count('/api/dgis/manual/status'),before)
                    manual.update(phase='available',busy=False,checked_at=time.time())
                    page.wait_for_function("() => document.querySelector('#stop').textContent==='Продолжить'")
                    self.assertEqual(len(posts),2);self.assertIn('каталогу',page.locator('#dgis-manual-status').inner_text())
                    self.assertTrue(page.locator('#dgis-manual-cancel').is_visible())
                    self.assertEqual(page.locator('#provider-2gis .nav-badge').text_content(),'Эксперимент')
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
                    screenshot=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/dgis-manual-mobile.png');page.screenshot(path=str(screenshot),full_page=True);print('SCREENSHOT',screenshot)
                    for width in [320,390,768,1440]:
                        page.set_viewport_size(dict(width=width,height=950))
                        self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
                        self.assertTrue(page.locator('#dgis-manual-start').evaluate('e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.height>=44}'))
                        if width>=768:self.assertLess(page.locator('#dgis-manual').bounding_box()['height'],200)
                    screenshot=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/dgis-manual-desktop.png');page.screenshot(path=str(screenshot),full_page=True);print('SCREENSHOT',screenshot)
                    page.locator('#stop').click();page.wait_for_timeout(200);self.assertEqual(posts[-1],('/api/jobs/'+A+'/resume',{}))
                    page.reload();page.locator('#dgis-manual-start').wait_for(state='visible');page.locator('#dgis-manual-start').click();page.locator('#dgis-manual-cancel').click();page.wait_for_timeout(200)
                    self.assertEqual(posts[-1],('/api/dgis/manual/cancel',{}))
                    self.assertTrue(page.locator('#dgis-manual-cancel').is_disabled());self.assertTrue(page.locator('#start').is_disabled())
                    manual.update(phase='idle',busy=False,job_id=None,checked_at=None)
                    page.wait_for_function("() => !document.querySelector('#dgis-manual-start').disabled")
                    # Reload while a server-owned verification is running must observe
                    # its completion, without recovering a prior resume proof.
                    manual.update(phase='checking',busy=True,job_id=A,checked_at=None)
                    page.reload();page.wait_for_timeout(300)
                    count=reads.count('/api/dgis/manual/status');page.wait_for_timeout(1200)
                    self.assertGreater(reads.count('/api/dgis/manual/status'),count)
                    manual.update(phase='available',busy=False,checked_at=time.time())
                    page.wait_for_function("() => !document.querySelector('#dgis-manual-start').disabled")
                    self.assertTrue(page.locator('#stop').is_disabled())
                    for overrides in [dict(job_id=B,checked_at=time.time()),dict(job_id=A,checked_at=time.time()-301)]:
                        confirm_override.clear();confirm_override.update(overrides)
                        page.locator('#dgis-manual-start').click();page.locator('#dgis-manual-confirm').wait_for(state='visible');page.locator('#dgis-manual-confirm').click();page.wait_for_timeout(200)
                        self.assertTrue(page.locator('#stop').is_disabled())
                    page.reload();page.locator('#dgis-manual-start').wait_for(state='visible');page.wait_for_timeout(200)
                    # Passive terminal status must not poll, nor recover old proof after reload.
                    count=reads.count('/api/dgis/manual/status');page.wait_for_timeout(1100)
                    self.assertEqual(reads.count('/api/dgis/manual/status'),count)
                    fixture_jobs.clear();page.reload();page.wait_for_timeout(300)
                    self.assertEqual(reads.count('/api/dgis/manual/status'),count)
                    self.assertEqual(errors,[])
                finally: browser.close()
        finally: server.shutdown();server.server_close();thread.join()

if __name__=='__main__': unittest.main(verbosity=2)
