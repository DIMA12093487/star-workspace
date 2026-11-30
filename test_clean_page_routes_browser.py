"""TESTONLY Chrome; staged router + current assets, GET fixtures only."""
from pathlib import Path
from urllib.parse import urlsplit
import unittest
from playwright.sync_api import sync_playwright
from test_clean_page_routes import SOURCES,PAGES
ROOT=Path(__file__).parent
STAGED=ROOT/'.staging/clean-page-routes/web/simple-parser.js'

class CleanPageBrowser(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page();self.page.set_default_timeout(4000)
  self.errors=[];self.writes=[];self.reads=[]
  self.jobs=[dict(id='a'*32,kind='maps',status='running',settings=dict(city='Москва',limit=10),results=[],progress=dict(accepted=2),errors=[])]
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if r.request.method!='GET':self.writes.append(path);return r.abort()
   self.reads.append(path)
   if path in ['/',*PAGES]:return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
   if path=='/simple-parser.js':return r.fulfill(body=STAGED.read_bytes(),content_type='text/javascript')
   asset=ROOT/'web'/path.lstrip('/')
   if asset.is_file():return r.fulfill(body=asset.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'image/svg+xml' if path.endswith('.svg') else 'application/octet-stream')
   if path=='/api/jobs':return r.fulfill(json=self.jobs)
   if path.startswith('/api/jobs/'):return r.fulfill(json=next(j for j in self.jobs if j['id']==path.split('/')[3]))
   if path in ['/api/google/auth/status','/api/google-maps/auth/status']:return r.fulfill(json=dict(phase='connected',connected=True))
   if path.startswith('/api/account-connections/'):return r.fulfill(json=dict(accounts=[],phase='disconnected',outbound_allowed=False))
   if path.startswith('/api/mailings/'):return r.fulfill(json=dict(accounts=[],templates=[]))
   if path.startswith('/api/lead-workspace/'):return r.fulfill(json=dict(accounts=[],rows=[],leads=[],items=[]))
   self.errors.append('Unexpected '+path);return r.abort()
  self.page.route('**/*',route)
 def tearDown(self):
  try:self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
  finally:self.browser.close();self.pw.stop()
 def test_history_selection_survives_working_pages_and_reload(self):
  self.jobs.append(dict(id='b'*32,kind='maps',status='completed',created_at='2026-11-01T00:00:00Z',settings=dict(city='Москва',limit=1),results=[dict(key='org:123',name='TESTONLY chosen',address='Москва, Тестовая, 1')],progress={},errors=[]))
  p=self.page;p.goto('http://testonly.invalid/yandex-maps-parser/history')
  p.locator('#history-select-all').click();self.assertEqual(p.locator('#history-selected-number').inner_text(),'1')
  p.locator('#tools-toggle').click();p.locator('#open-mailings').click();p.wait_for_url('**/mailings*')
  p.locator('.app-header a.brand').click();p.wait_for_url('**/yandex-maps-parser');p.locator('#view-history').click()
  self.assertEqual(p.locator('#history-selected-number').inner_text(),'1')
  p.reload();p.wait_for_function("()=>document.querySelector('#history-selected-number').textContent==='1'")
  p.locator('#sources-toggle').click();p.locator('#provider-google').click();self.assertEqual(p.locator('#history-selected-number').inner_text(),'0')
  p.locator('#sources-toggle').click();p.locator('#provider-yandex').click();self.assertEqual(p.locator('#history-selected-number').inner_text(),'1')

 def test_legacy_hashes_are_canonical_and_exports_match_server(self):
  p=self.page
  for legacy,path in [('#/connections?provider=email','/connections/email'),('#/connections?provider=whatsapp','/connections/whatsapp'),('#/connections','/connections/telegram'),('#/mailings?job='+'a'*32,'/mailings'),('#/leads','/mailings'),('#/history','/yandex-maps-parser/history'),('#/console','/yandex-maps-parser/console')]:
   p.goto('http://testonly.invalid/'+legacy);self.assertEqual(urlsplit(p.url).path,path);self.assertEqual(urlsplit(p.url).fragment,'')
  exported=p.evaluate('Object.keys(SimpleParser.workspaceRoutes)')
  self.assertEqual(set(exported),set(PAGES))
  self.assertIsNone(p.evaluate("SimpleParser.resolveWorkspaceRoute({pathname:'/unknown',hash:'',search:''})"))
  self.assertIsNone(p.evaluate("SimpleParser.resolveWorkspaceRoute({pathname:'/unknown',hash:'#//evil.invalid',search:''})"))

 def test_click_history_source_back_forward_preserves_draft_and_jobs(self):
  p=self.page;p.goto('http://testonly.invalid/yandex-maps-parser')
  p.locator('#city').fill('Казань');p.locator('#view-history').click()
  self.assertEqual(urlsplit(p.url).path,'/yandex-maps-parser/history')
  p.locator('#sources-toggle').click();p.locator('#provider-google').click()
  self.assertEqual(urlsplit(p.url).path,'/google-maps-parser/history')
  p.locator('#view-console').click();self.assertEqual(urlsplit(p.url).path,'/google-maps-parser/console')
  p.go_back();self.assertEqual(p.locator('#view-history').get_attribute('aria-selected'),'true')
  p.go_back();self.assertEqual(p.locator('body').get_attribute('data-provider'),'yandex')
  self.assertEqual(p.locator('#view-history').get_attribute('aria-selected'),'true')
  p.go_forward();self.assertEqual(p.locator('body').get_attribute('data-provider'),'google')
  p.reload();self.assertEqual(p.locator('#view-history').get_attribute('aria-selected'),'true')
  p.locator('#view-companies').click();self.assertEqual(p.locator('#city').input_value(),'Казань')
  p.wait_for_function("()=>document.querySelectorAll('#source-progress [data-job-id]').length===1")
  self.assertTrue(p.locator('#source-progress').is_visible())
  p.locator('#tools-toggle').click();p.locator('#open-mailings').click()
  p.wait_for_url('**/mailings*');self.assertTrue(p.locator('#leads-workspace').is_visible())
  p.wait_for_function("()=>document.querySelectorAll('#source-progress [data-job-id]').length===1")
  p.locator('.app-header a.brand').click();p.wait_for_url('**/google-maps-parser')
  self.assertEqual(p.locator('#city').input_value(),'Казань')
  p.locator('#connections-toggle').click();p.locator('#whatsapp-account-connect').click();p.wait_for_url('**/connections/whatsapp')
  p.wait_for_function("()=>document.querySelectorAll('#source-progress [data-job-id]').length===1")
  p.wait_for_timeout(3300);self.assertGreater(self.reads.count('/api/jobs/'+'a'*32),1)

 def test_root_replace_and_every_deep_page_reload(self):
  p=self.page;p.goto('http://testonly.invalid/')
  self.assertEqual(urlsplit(p.url).path,SOURCES['yandex'])
  initial=p.evaluate('history.length')
  p.evaluate("localStorage.setItem('repustar.simple.provider','google')")
  p.goto('http://testonly.invalid/');self.assertEqual(urlsplit(p.url).path,SOURCES['google'])
  self.assertLessEqual(p.evaluate('history.length'),initial+1)
  for path in PAGES:
   with self.subTest(path=path):
    p.goto('http://testonly.invalid'+path);p.reload()
    self.assertEqual(urlsplit(p.url).path,path)
    if path.startswith('/connections/'):
     self.assertTrue(p.locator('#account-connections').is_visible())
     self.assertEqual(p.locator('#account-connections-title').inner_text(),{'telegram':'Telegram','whatsapp':'WhatsApp','email':'Почта'}[path.split('/')[-1]])
    elif path=='/mailings':self.assertTrue(p.locator('#leads-workspace').is_visible())
    else:
     provider=next(k for k,v in SOURCES.items() if path.startswith(v));self.assertEqual(p.locator('body').get_attribute('data-provider'),provider)
     if provider in ['yandex','google','2gis']:
      view=path.rsplit('/',1)[-1];view=view if view in ['history','console'] else 'companies'
      self.assertEqual(p.locator('#view-'+view).get_attribute('aria-selected'),'true')
