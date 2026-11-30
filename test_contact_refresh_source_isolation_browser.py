"""Real Chromium/controller isolation; injected fetch only, zero live requests.
REP_CONTACT_ISOLATION_JS overrides the staged JS for root verification.
"""
import os
from pathlib import Path
import unittest
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
JS=Path(os.environ.get('REP_CONTACT_ISOLATION_JS',str(ROOT/'.staging/source-isolation/web/simple-parser.js')))
HARNESS=r'''() => {
 const kinds=['maps','google_maps','dgis'];
 const jobs=kinds.map((kind,i)=>({id:String.fromCharCode(97+i).repeat(32),kind,status:'completed',settings:{city:'Москва',limit:3},results:[{key:'same-key',name:kind,source:kind==='maps'?'yandex':kind==='dgis'?'2gis':'google'}]}));
 const idle=()=>({status:'idle',percent:0}),op=(kind,status='running',percent=50)=>({id:kind+'-op',kind,status,percent,total:2,processed:1});
 const replies=Object.fromEntries(kinds.map(k=>[k,idle()])),gets=[],posts=[];let handler=null;
 const response=(data,ok=true)=>({ok,status:ok?200:409,text:async()=>JSON.stringify(data)});
 const app=SimpleParser.createController({fetch:async(url,options)=>{
   const kind=new URL(url,'http://fixture.invalid').searchParams.get('kind')||app.state.sourceKind;
   if(handler){const result=handler(url,options,kind);if(result!==undefined)return result;}
   if(url==='/api/jobs')return response(jobs);
   if(options?.method==='POST'){const body=JSON.parse(options.body);posts.push(body);return response(op(body.kind,'queued',0));}
   gets.push([url,options?.cache]);return response(replies[kind]||idle());
 }});
 window.h={app,jobs,replies,gets,posts,response,op,idle,setHandler:value=>handler=value};
}'''
class ContactRefreshSourceIsolationBrowser(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.pw.stop()
 def setUp(self):
  self.page=self.browser.new_page();self.page.route('**/*',lambda route:route.abort());self.page.add_script_tag(content=JS.read_text(encoding='utf-8'));self.page.evaluate(HARNESS)
 def tearDown(self):self.page.close()
 def run_js(self,script):return self.page.evaluate('async()=>{const {app,jobs,replies,gets,posts,response,op,idle}=h;'+script+'}')
 def test_pending_operation_and_same_key_selection_are_per_provider(self):
  result=self.run_js('''
   app.setSource('maps');await app.load();await app.pollContacts();app.setAllSelected(true);
   let finish;h.setHandler((url,o)=>o?.method==='POST'?new Promise(r=>finish=r):undefined);
   const pending=app.refreshContacts();app.setSource('google_maps');await app.pollContacts();
   const other={pending:app.state.contactRefreshPending,op:app.state.contactRefresh,selection:app.state.selection};
   app.setAllSelected(true);app.setSource('maps');const restored=app.state.selection;
   finish(response(op('maps','queued',0)));await pending;
   app.setSource('google_maps');return {other,restored,google:app.state.selection,pending:app.state.contactRefreshPending,kind:app.state.contactRefresh?.kind};''')
  self.assertFalse(result['other']['pending']);self.assertEqual(result['other']['selection'],[])
  self.assertEqual(result['other']['op']['status'],'idle');self.assertEqual(result['restored'],[dict(job_id='a'*32,key='same-key')])
  self.assertEqual(result['google'],[dict(job_id='b'*32,key='same-key')]);self.assertFalse(result['pending']);self.assertIsNone(result.get('kind'))
 def test_late_get_cannot_replace_other_source_or_clear_its_checking(self):
  result=self.run_js('''
   app.setSource('maps');await app.load();let finish;
   h.setHandler((url,o,kind)=>url.startsWith('/api/contact-refresh')&&kind!=='google_maps'?new Promise(r=>finish=r):undefined);
   const read=app.pollContacts();app.setSource('google_maps');
   const checking=app.state.contactRefreshChecking;finish(response(op('maps')));await read;
   const after={op:app.state.contactRefresh,checking:app.state.contactRefreshChecking,error:app.state.contactRefreshError};
   h.setHandler(null);await app.pollContacts();app.setSource('maps');return {checking,after,restored:app.state.contactRefresh,gets};''')
  self.assertTrue(result['checking']);self.assertIsNone(result['after']['op']);self.assertTrue(result['after']['checking']);self.assertEqual(result['after']['error'],'')
  self.assertEqual(result['restored']['kind'],'maps');self.assertIn(['/api/contact-refresh?kind=google_maps','no-store'],result['gets'])
 def test_mismatched_or_missing_nonidle_kind_is_rejected(self):
  for reply in (dict(id='foreign',kind='dgis',status='running',percent=70),dict(id='legacy',status='running',percent=70),dict(kind='dgis',status='idle')):
   with self.subTest(reply=reply):
    result=self.page.evaluate('''async reply=>{const {app,replies}=h;app.setSource('maps');replies.maps=reply;await app.pollContacts();return {op:app.state.contactRefresh,uncertain:app.state.contactRefreshUncertain,error:app.state.contactRefreshError};}''',reply)
    self.assertIsNone(result['op']);self.assertTrue(result['uncertain']);self.assertEqual(result['error'],'Не удалось проверить обновление')
 def test_late_post_error_stays_with_origin_and_recovers_only_origin(self):
  result=self.run_js('''
   app.setSource('maps');await app.load();await app.pollContacts();app.setAllSelected(true);let reject;
   h.setHandler((url,o)=>o?.method==='POST'?new Promise((r,j)=>reject=j):undefined);
   const post=app.refreshContacts();app.setSource('dgis');await app.pollContacts();reject(new Error('secret'));await post;
   const other={error:app.state.contactRefreshError,pending:app.state.contactRefreshPending,uncertain:app.state.contactRefreshUncertain};
   app.setSource('maps');return {other,error:app.state.contactRefreshError,gets};''')
  self.assertEqual(result['other'],dict(error='',pending=False,uncertain=False));self.assertEqual(result['error'],'Не удалось обновить карточки')
  self.assertEqual([g[0] for g in result['gets']],['/api/contact-refresh?kind=maps','/api/contact-refresh?kind=dgis','/api/contact-refresh?kind=maps'])
 def test_terminal_reload_accepts_only_origin_kind_and_retries_failure(self):
  result=self.run_js('''
   app.setSource('maps');await app.load();await app.pollContacts();app.setAllSelected(true);
   replies.maps=op('maps','completed',100);let finish,started;const ready=new Promise(r=>started=r);
   h.setHandler(url=>url==='/api/jobs'?new Promise(r=>{finish=r;started();}):undefined);
   const read=app.pollContacts();await ready;
   app.setSource('google_maps');await app.pollContacts();finish(response({error:'temporary'},false));await read;
   const otherError=app.state.error;
   const changed=structuredClone(jobs);changed[0].results[0].name='fresh maps';changed[1].results[0].name='foreign stale';
   h.setHandler(url=>url==='/api/jobs'?response(changed):undefined);
   app.setSource('maps');await app.pollContacts();
   return {otherError,names:app.state.jobs.map(j=>[j.kind,j.results[0].name]),selection:app.state.selection,percent:app.state.contactRefresh.percent};''')
  self.assertEqual(result['otherError'],'');self.assertIn(['maps','fresh maps'],result['names']);self.assertIn(['google_maps','google_maps'],result['names']);self.assertEqual(result['percent'],100);self.assertEqual(len(result['selection']),1)
 def test_each_provider_reload_recovers_own_operation(self):
  result=self.run_js('''
   await app.load();for(const kind of ['maps','google_maps','dgis'])replies[kind]=op(kind,kind==='dgis'?'interrupted':'running',kind==='maps'?25:kind==='google_maps'?50:75);
   const states=[];for(const kind of ['maps','google_maps','dgis']){app.setSource(kind);await app.pollContacts();states.push([app.state.contactRefresh.kind,app.state.contactRefresh.percent,app.state.contactRefreshError]);}
   return {states,posts};''')
  self.assertEqual(result['states'],[['maps',25,''],['google_maps',50,''],['dgis',75,'Обновление прервано']]);self.assertEqual(result['posts'],[])

class ContactRefreshRenderedIsolation(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.pw.stop()
 def test_real_navigation_pending_progress_selection_and_reload_are_source_scoped(self):
  from urllib.parse import urlsplit,parse_qs
  from playwright.sync_api import expect
  kinds=['maps','google_maps','dgis'];ops={kind:dict(status='idle',percent=0) for kind in kinds};posts=[];held=[];errors=[]
  jobs=[dict(id=chr(97+i)*32,kind=kind,status='completed',created_at='2026-11-12T10:00:00Z',settings=dict(city='Москва',limit=3),results=[dict(key='shared',name=kind,city='Москва',address='Москва, Тестовая, 1',rating=4.1,reviews=12)]) for i,kind in enumerate(kinds)]
  context=self.browser.new_context();page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
  def route(r):
   parsed=urlsplit(r.request.url);path=parsed.path
   if r.request.method!='GET':
    self.assertEqual(path,'/api/contact-refresh');body=r.request.post_data_json;posts.append(body)
    ops[body['kind']]=dict(id=body['kind']+'-operation',kind=body['kind'],status='running',total=1,processed=0,percent=0)
    if body['kind']=='maps':held.append(r);return
    return r.fulfill(status=202,json=ops[body['kind']])
   if path=='/api/contact-refresh':
    kind=parse_qs(parsed.query).get('kind',['maps'])[0];return r.fulfill(json=ops[kind])
   if path=='/api/jobs':return r.fulfill(json=jobs)
   if path.startswith('/api/'):return r.fulfill(json=dict(connected=False,items=[],accounts=[],templates=[]))
   if path.endswith('/history'):return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
   asset=JS if path=='/simple-parser.js' else ROOT/'web'/path.lstrip('/')
   if asset.is_file():return r.fulfill(body=asset.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'image/png')
   return r.fulfill(status=404,body='')
  context.route('**/*',route)
  def switch(provider):page.locator('#provider-'+provider).evaluate('(button)=>button.click()')
  button=page.locator('#contact-refresh');progress=page.locator('#contact-refresh-progress');percent=page.locator('#contact-refresh-percent');selected=page.locator('#history-selected-number')
  try:
   page.goto('http://source-isolation.invalid/yandex-maps-parser/history');expect(page.locator('#all-history-rows tr')).to_have_count(1)
   page.locator('#all-history-rows input').check();expect(button).to_be_enabled();button.click();expect(button).to_have_attribute('aria-busy','true')
   switch('google');expect(selected).to_have_text('0');expect(progress).to_be_hidden();expect(button).to_have_attribute('aria-busy','false')
   held[0].fulfill(status=202,json=ops['maps']);expect(progress).to_be_hidden()
   page.locator('#all-history-rows input').check();expect(button).to_be_enabled();button.click()
   ops['google_maps']['percent']=25;expect(percent).to_have_text('25%')
   switch('2gis');expect(selected).to_have_text('0');expect(progress).to_be_hidden()
   page.locator('#all-history-rows input').check();expect(button).to_be_enabled();button.click()
   ops['dgis']['percent']=75;expect(percent).to_have_text('75%')
   ops['maps']['percent']=50
   for provider,kind,number in [('yandex','maps','50%'),('google','google_maps','25%'),('2gis','dgis','75%')]:
    switch(provider);expect(selected).to_have_text('1');expect(percent).to_have_text(number);expect(button).to_be_disabled()
    page.reload();expect(selected).to_have_text('1');expect(percent).to_have_text(number);expect(button).to_be_disabled()
   self.assertEqual(posts,[dict(kind=kind,keys=['shared']) for kind in kinds]);self.assertEqual(errors,[])
  finally:
   for request in held:
    try:request.fulfill(status=202,json=ops['maps'])
    except Exception:pass
   context.close()

if __name__=='__main__':unittest.main()
