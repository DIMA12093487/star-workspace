"""Isolated staged UI. All requests intercepted; never a live POST.
Run: python -m unittest test_selected_contact_refresh_browser -v
Override assets: REP_CONTACT_REFRESH_WEB=C:/.../web (root compatibility).
"""
import copy
import os
import unittest
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parent
WEB=Path(os.environ.get('REP_CONTACT_REFRESH_WEB',str(ROOT/'.staging/selected-contact-refresh/web')))
ART=ROOT/'.staging/selected-contact-refresh/screenshots'
ROW=dict(key='org:1001',name='Тестовая компания',city='Москва',address='Москва, Тестовая, 1',rating=4.1,reviews=12,phones=['+79990000001'])
JOB=dict(id='a'*32,kind='maps',status='completed',created_at='2026-11-12T10:00:00Z',settings=dict(city='Москва',limit=3),results=[ROW,{**ROW,'key':'org:1002','name':'Вторая'},{**ROW,'key':'org:1003','name':'Не выбрана'}])
class SelectedContactRefreshBrowser(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True);ART.mkdir(parents=True,exist_ok=True)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.pw.stop()
 def setUp(self):
  self.jobs=[copy.deepcopy(JOB),{**copy.deepcopy(JOB),'id':'b'*32,'created_at':'2026-11-11T10:00:00Z'}, {**copy.deepcopy(JOB),'id':'c'*32,'kind':'google_maps'}, {**copy.deepcopy(JOB),'id':'d'*32,'kind':'dgis'}]
  self.op=dict(status='idle',total=0,processed=0,percent=0);self.posts=[];self.gets=[];self.errors=[];self.reject=0;self.get_error=False
  self.context=self.browser.new_context(viewport=dict(width=1440,height=1100));self.hold_post=False;self.pending_route=None;self.baseline=False;self.p=self.context.new_page();self.p.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path;method=r.request.method
   if method!='GET':
    self.posts.append((path,r.request.post_data_json))
    if path!='/api/contact-refresh':return r.fulfill(status=409,json={})
    if self.reject:return r.fulfill(status=self.reject,json=dict(error='technical stack secret'))
    self.op=dict(id='refresh-1',kind=r.request.post_data_json['kind'],status='queued',total=len(r.request.post_data_json['keys']),processed=0,percent=0,updated=0,unavailable=0)
    if self.hold_post:self.pending_route=r;return
    return r.fulfill(status=202,json=self.op)
   self.gets.append(path)
   if path=='/api/contact-refresh':
    kind=parse_qs(urlsplit(r.request.url).query).get('kind',[None])[0]
    op=self.op if kind is None or self.op.get('kind') in (None,kind) else dict(status='idle',total=0,processed=0,percent=0)
    return r.fulfill(status=503 if self.get_error else 200,json={} if self.get_error else op)
   if path=='/api/jobs':
    if getattr(self,'jobs_fail_once',False):
     self.jobs_fail_once=False;return r.fulfill(status=503,json=dict(error='temporary fixture failure'))
    return r.fulfill(json=self.jobs)
   if path.startswith('/api/'):return r.fulfill(json=dict(connected=False,items=[],accounts=[],templates=[]))
   if path=='/' or path.endswith('-parser') or path.endswith('/history') or path=='/mailings':return r.fulfill(body=((ROOT/'web' if self.baseline else WEB)/'simple-parser.html').read_bytes(),content_type='text/html')
   f=(ROOT/'web' if self.baseline else WEB)/path.lstrip('/')
   if not f.is_file():f=ROOT/'web'/path.lstrip('/')
   if f.is_file():return r.fulfill(body=f.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'image/svg+xml' if path.endswith('.svg') else 'font/woff2')
   return r.fulfill(status=404,json={})
  self.context.route('**/*',route)
 def tearDown(self):
  self.assertEqual(self.errors,[]);self.assertTrue(all(path=='/api/contact-refresh' for path,_ in self.posts));self.context.close()
 def open(self,path='/yandex-maps-parser/history'):
  self.p.goto('http://selected-refresh.test'+path);expect(self.p.locator('#all-history-rows tr')).to_have_count(3)
 def select(self):
  for key in ['org:1001','org:1002']:self.p.locator('#all-history-rows input[data-key="'+key+'"]').check()
 def button(self):return self.p.get_by_role('button',name='Обновить карточки',exact=True)
 def test_map_link_captions_match_provider_in_results_history_and_details(self):
  for provider,kind,source,key,url,label in (
   ('2gis','dgis','2gis','2gis:123','https://2gis.ru/moscow/firm/123','2ГИС'),
   ('google','google_maps','google','google:321','https://www.google.com/maps?cid=321','Google Карты'),
   ('yandex','maps','yandex','org:1001','https://yandex.ru/maps/org/1001/','Яндекс.Карты')):
   with self.subTest(provider=provider):
    job=copy.deepcopy(JOB);job['kind']=kind
    for index,row in enumerate(job['results']):
     identity=str(123+index) if source=='2gis' else str(321+index) if source=='google' else str(1001+index)
     row.update(source=source,key=('2gis:' if source=='2gis' else 'google:' if source=='google' else 'org:')+identity,firm_id=identity,maps_url=url if not index else ('https://2gis.ru/moscow/firm/'+identity if source=='2gis' else 'https://www.google.com/maps?cid='+identity if source=='google' else 'https://yandex.ru/maps/org/'+identity+'/'))
    self.jobs=[job]
    for view in ('','/history'):
     self.p.goto('http://selected-refresh.test/'+{'yandex':'yandex-maps-parser','google':'google-maps-parser','2gis':'2gis-parser'}[provider]+view)
     table=self.p.locator('#all-history-rows' if view else '#rows')
     expect(table.locator('a.maps-link')).to_have_count(3)
     target=table.locator('a.maps-link[href="'+url+'"]')
     self.assertEqual(target.inner_text(),label)
     self.assertEqual(target.get_attribute('href'),url)
     target.locator('xpath=ancestor::tr').locator('button.company-name').click()
     direct=self.p.locator('#details-body .company-links a').first
     self.assertEqual(direct.inner_text(),label)
     self.assertEqual(direct.get_attribute('href'),url)
     self.p.locator('#details-close').click()
    self.assertEqual(self.posts,[])

 def test_full_card_copy_and_pending_accessibility(self):
  self.open();expect(self.button()).to_be_disabled()
  expect(self.button()).to_have_attribute('title','Обновить контакты, рейтинг, отзывы, филиалы и сайт выбранных карточек')
  expect(self.p.locator('#contact-refresh-toolbar')).to_have_attribute('aria-label','Обновление выбранных карточек')
  expect(self.p.locator('#contact-refresh-bar')).to_have_attribute('aria-label','Обновление карточек')
  self.select();self.hold_post=True;self.button().click()
  expect(self.button()).to_have_text('Обновить карточки');expect(self.button()).to_have_attribute('aria-busy','true')
  expect(self.p.locator('#contact-refresh-progress')).to_be_visible()
  self.pending_route.fulfill(status=202,json=self.op)
 def test_selected_snapshot_lifecycle_and_layout(self):
  self.open();expect(self.button()).to_be_disabled();expect(self.p.locator('#contact-refresh-progress')).to_be_hidden();self.select();expect(self.button()).to_be_enabled();self.button().click()
  expect(self.button()).to_be_disabled();self.assertEqual(self.posts,[('/api/contact-refresh',dict(kind='maps',keys=['org:1001','org:1002']))])
  expect(self.p.locator('#contact-refresh-progress')).to_be_visible();expect(self.p.locator('#contact-refresh-percent')).to_have_text('0%')
 def test_immediate_pending_progress_and_double_click(self):
  self.open();self.select();self.hold_post=True;self.button().click()
  expect(self.button()).to_be_disabled();expect(self.p.locator('#contact-refresh-progress')).to_be_visible();expect(self.p.locator('#contact-refresh-percent')).to_have_text('0%')
  self.button().evaluate('(n)=>{n.click();n.dispatchEvent(new MouseEvent("click",{bubbles:true}))}');self.assertEqual(len(self.posts),1)
  self.pending_route.fulfill(status=202,json=self.op);expect(self.p.locator('#contact-refresh-percent')).to_have_text('0%')
 def test_actual_progress_terminal_reload_and_selection(self):
  self.open();self.select();self.button().click();expect(self.button()).to_be_disabled()
  self.p.locator('#all-history-rows input[data-key="org:1002"]').uncheck()
  self.op.update(status='running',processed=1,percent=50)
  expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%');expect(self.p.locator('#contact-refresh-bar')).to_have_attribute('aria-valuenow','50')
  self.p.wait_for_timeout(1700);expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%')
  for width in (1440,320):
   self.p.set_viewport_size(dict(width=width,height=1100));self.p.locator('#contact-refresh-toolbar').scroll_into_view_if_needed()
   b=self.button().bounding_box();bar=self.p.locator('#contact-refresh-progress').bounding_box();panel=self.p.locator('#history-filter-panel').bounding_box();head=self.p.locator('#history-table-container thead').bounding_box()
   self.assertTrue(self.p.locator('#contact-refresh-toolbar').evaluate('(n)=>n.closest("th")?.textContent.includes("Контакты")===true'))
   self.assertGreaterEqual(b['y'],head['y']);self.assertLessEqual(b['y']+b['height'],head['y']+head['height']+1)
   label=self.p.locator('.history-contacts-heading-inner>span').bounding_box()
   self.assertGreaterEqual(b['x'],label['x']+label['width']+4)
   self.assertGreaterEqual(bar['x'],b['x']+b['width']);self.assertAlmostEqual(bar['y']+bar['height']/2,b['y']+b['height']/2,delta=2)
   self.assertTrue(self.p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
   self.p.screenshot(path=str(ART/('history-'+str(width)+'.png')),full_page=True)
   self.p.locator('#contact-refresh-toolbar').screenshot(path=str(ART/('toolbar-'+str(width)+'.png')))
  for j in self.jobs:
   if j['kind']=='maps':j['results'][0]['emails']=['fresh@example.com']
  before=self.gets.count('/api/jobs');self.op.update(status='completed',processed=2,percent=100,updated=2)
  expect(self.p.locator('#all-history-rows')).to_contain_text('fresh@example.com')
  self.assertGreater(self.gets.count('/api/jobs'),before);expect(self.button()).to_be_enabled()
  expect(self.p.locator('#history-selected-number')).to_have_text('1');self.assertEqual(len(self.posts),1)
 def test_terminal_jobs_failure_retries_without_post_or_manual_reload(self):
  self.open();self.select();self.button().click();expect(self.button()).to_be_disabled()
  self.p.locator('#all-history-rows input[data-key="org:1002"]').uncheck()
  self.op.update(status='running',processed=1,percent=50)
  expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%')
  for job in self.jobs:
   if job['kind']=='maps':job['results'][0]['emails']=['recovered@example.com']
  before=self.gets.count('/api/jobs');self.jobs_fail_once=True
  self.op.update(status='completed',processed=2,percent=100,updated=2)
  expect(self.p.locator('#all-history-rows')).to_contain_text('recovered@example.com',timeout=7000)
  self.assertGreaterEqual(self.gets.count('/api/jobs'),before+2)
  expect(self.p.locator('#contact-refresh-percent')).to_have_text('100%')
  expect(self.p.locator('#history-selected-number')).to_have_text('1')
  expect(self.p.locator('#all-history-rows input[data-key="org:1001"]')).to_be_checked()
  expect(self.p.locator('#all-history-rows input[data-key="org:1002"]')).not_to_be_checked()
  self.assertEqual(len(self.posts),1)
 def test_reload_route_provider_and_operation_recovery_no_post(self):
  self.open();self.select();self.button().click();self.op.update(status='running',processed=1,percent=50)
  self.p.locator('#view-companies').click();self.p.locator('#view-history').click();expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%')
  self.p.reload();expect(self.p.locator('#history-selected-number')).to_have_text('2');expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%');expect(self.button()).to_be_disabled()
  for path in ['/google-maps-parser/history','/2gis-parser/history']:
   self.open(path);expect(self.p.locator('#contact-refresh-progress')).to_be_hidden();expect(self.p.locator('#contact-refresh-error')).to_have_text('');expect(self.p.locator('#history-selected-number')).to_have_text('0')
  self.open('/yandex-maps-parser/history');expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%');expect(self.button()).to_be_disabled()
  self.p.goto('http://selected-refresh.test/mailings');self.p.wait_for_timeout(1700);self.assertGreaterEqual(self.gets.count('/api/contact-refresh'),5)
  self.open();expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%');self.assertEqual(len(self.posts),1)
 def test_provider_payloads_and_navigation_never_starts_work(self):
  for path,kind in [('/google-maps-parser/history','google_maps'),('/2gis-parser/history','dgis')]:
   self.op=dict(status='idle',processed=0,total=0,percent=0);self.open(path);self.select();self.assertEqual(len(self.posts),0 if kind=='google_maps' else 1)
   self.button().click();expect(self.button()).to_be_disabled();self.assertEqual(self.posts[-1][1],dict(kind=kind,keys=['org:1001','org:1002']))
 def test_terminal_failures_and_get_recovery(self):
  self.op=dict(id='old',kind='maps',status='running',total=2,processed=1,percent=50);self.open();expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%')
  self.get_error=True;expect(self.p.locator('#contact-refresh-error')).to_have_text('Не удалось проверить обновление');expect(self.p.locator('#contact-refresh-percent')).to_have_text('50%')
  self.get_error=False;self.op.update(status='interrupted');expect(self.p.locator('#contact-refresh-error')).to_have_text('Обновление прервано')
  self.select();expect(self.button()).to_be_enabled();self.op.update(status='failed',error='technical secret');expect(self.p.locator('#contact-refresh-error')).to_have_text('Не удалось обновить карточки');self.assertEqual(self.posts,[])
 def test_post_failure_is_concise_and_retry_is_explicit(self):
  self.open();self.select();self.reject=400;self.button().click()
  expect(self.p.locator('#contact-refresh-error')).to_have_text('Не удалось обновить карточки')
  expect(self.button()).to_be_enabled();self.assertEqual(len(self.posts),1);self.p.wait_for_timeout(1700);self.assertEqual(len(self.posts),1)
  expect(self.p.locator('#contact-refresh-error')).to_have_text('Не удалось обновить карточки')
 def test_zero_selection_busy_source_and_conflict_recovery(self):
  self.jobs[0]['status']='running';self.open();self.select();expect(self.button()).to_be_disabled();self.button().evaluate('(n)=>n.dispatchEvent(new MouseEvent("click",{bubbles:true}))');self.assertEqual(self.posts,[])
  self.jobs[0]['status']='completed';self.p.reload();expect(self.button()).to_be_enabled()
  self.reject=409;self.op=dict(id='other',kind='maps',status='running',total=5,processed=1,percent=20);self.button().click();expect(self.button()).to_be_disabled();expect(self.p.locator('#contact-refresh-percent')).to_have_text('20%');self.assertEqual(len(self.posts),1)
 def test_initial_get_failure_is_fail_closed(self):
  self.get_error=True;self.open();self.select();expect(self.p.locator('#contact-refresh-error')).to_have_text('Не удалось проверить обновление');expect(self.button()).to_be_disabled()
  self.get_error=False;expect(self.button()).to_be_enabled();expect(self.p.locator('#contact-refresh-progress')).to_be_hidden();self.assertEqual(self.posts,[])
 def test_filters_icons_and_shared_theme_unchanged(self):
  measure='''() => {document.getAnimations().forEach(a=>{a.pause();a.currentTime=0});const selectors=['#history-filter-panel','#history-filter-form','#history-actions','#workspace-sidebar'];return {controls:[...document.querySelectorAll('#history-filter-form input,#history-filter-form select,#history-actions button,#history-actions select')].map(n=>[n.id,n.name,n.type,n.textContent,n.getAttribute('aria-label')]),surfaces:selectors.map(s=>{const n=document.querySelector(s),c=getComputedStyle(n),r=n.getBoundingClientRect();return [s,r.x,r.y,r.width,r.height,c.background,c.boxShadow,c.backdropFilter,c.font,c.color]}),aurora:['::before','::after'].map(s=>{const c=getComputedStyle(document.body,s);return [c.backgroundImage,c.animationName,c.animationDuration]}),icons:[...document.querySelectorAll('#all-history-rows a[data-contact] svg')].map(n=>[n.outerHTML,getComputedStyle(n).color])};}'''
  for width in (1440,320):
   self.p.set_viewport_size(dict(width=width,height=1100));self.open();self.p.wait_for_timeout(300);current=self.p.evaluate(measure)
   self.baseline=True;self.p.reload();expect(self.p.locator('#all-history-rows tr')).to_have_count(3);self.p.wait_for_timeout(300);baseline=self.p.evaluate(measure)
   self.assertEqual(current,baseline);self.baseline=False
  self.assertEqual(self.posts,[])
 def test_controller_double_guard_snapshot_and_initial_pending(self):
  self.open()
  result=self.p.evaluate('''async (jobs)=>{
   let finish;const posts=[];const app=SimpleParser.createController({fetch:async(url,options)=>{if(url==='/api/jobs')return {ok:true,text:async()=>JSON.stringify(jobs)};if(options?.method==='POST'){posts.push(JSON.parse(options.body));await new Promise(resolve=>finish=resolve);return {ok:true,text:async()=>JSON.stringify({id:'gate',status:'queued',total:2,processed:0,percent:0})};}return {ok:true,text:async()=>JSON.stringify({status:'idle'})};}});
   app.setSource('maps');await app.load();await app.pollContacts();app.setSelected(jobs[0].id,'org:1001',true);app.setSelected(jobs[0].id,'org:1002',true);
   const first=app.refreshContacts();const pending=app.state.contactRefreshPending;app.setSelected(jobs[0].id,'org:1002',false);await app.refreshContacts();finish();await first;
   return {posts,pending,selection:app.state.selection};
  }''',self.jobs)
  self.assertTrue(result['pending']);self.assertEqual(result['posts'],[dict(kind='maps',keys=['org:1001','org:1002'])]);self.assertEqual(len(result['selection']),1)
if __name__=='__main__':unittest.main()
