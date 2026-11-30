"""TESTONLY: live header indicators; all HTTP intercepted, no real auth/search."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32

class HeaderLiveStatus(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':1000});self.page.set_default_timeout(3000)
  self.errors=[];self.writes=[];self.states={'telegram':'disconnected','whatsapp':'connected','email':'disconnected'};self.failing=set();self.google_phase='connected'
  self.job=dict(id=A,kind='maps',status='running',settings=dict(query='TESTONLY',city='Москва',limit=10),results=[],progress=dict(reviewed=2,accepted=0),errors=[])
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if r.request.method!='GET':self.writes.append(path);return r.abort()
   if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
   if path in ['/simple-parser.js','/simple-parser.css','/account-workspace.js','/account-workspace.css']:return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
   if path.startswith('/fonts/'):return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='font/woff2')
   if path.startswith('/brand-'):return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='image/svg+xml' if path.endswith('.svg') else 'image/png' if path.endswith('.png') else 'image/x-icon')
   if path=='/api/jobs':return r.fulfill(json=[self.job])
   if path=='/api/jobs/'+A:return r.fulfill(json=self.job)
   if path=='/api/google/auth/status':return r.fulfill(json={'phase':self.google_phase,'connected':self.google_phase=='connected'})
   if path=='/api/google-maps/auth/status':return r.fulfill(json={'phase':'connected','connected':True})
   if path.startswith('/api/account-connections/'):
    provider=path.split('/')[-2]
    if provider in self.failing:return r.fulfill(status=503,json={'error':'TESTONLY unavailable'})
    return r.fulfill(json={'phase':self.states[provider],'message':'TESTONLY','outbound_allowed':False})
   self.errors.append('Unexpected request: '+path);return r.abort()
  self.page.route('**/*',route)
 def tearDown(self):
  self.browser.close();self.pw.stop()
 def test_search_dot_animates_only_while_search_is_active(self):
  p=self.page;p.goto('http://testonly.invalid/');p.wait_for_function("()=>document.getElementById('job-status').dataset.active==='true'")
  animation=lambda:p.locator('#job-status').evaluate("e=>getComputedStyle(e,'::before').animationName")
  self.assertNotEqual(animation(),'none')
  p.locator('#sources-toggle').click();p.locator('#provider-google').click();self.assertNotEqual(animation(),'none')
  p.emulate_media(reduced_motion='reduce');self.assertEqual(animation(),'none');p.emulate_media(reduced_motion='no-preference')
  self.job['status']='completed'
  p.wait_for_function("()=>document.getElementById('job-status').dataset.active==='false'",timeout=4000)
  self.assertEqual(animation(),'none');self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

 def test_connection_badges_are_live_and_shared_across_pages(self):
  p=self.page
  for route in ['', '#/mailings', '#/connections']:
   with self.subTest(route=route):
    p.goto('http://testonly.invalid/'+route)
    p.wait_for_function("()=>document.getElementById('whatsapp-connect-state')?.textContent==='Подключён' && document.getElementById('telegram-connect-state')?.textContent==='Не подключён'")
    self.assertEqual(p.locator('#google-auth-status').text_content(),'Google Таблицы подключён')
    self.assertEqual(p.locator('#whatsapp-connect-state').get_attribute('data-phase'),'connected')
    p.set_viewport_size({'width':320,'height':900});p.locator('#connections-toggle').click()
    self.assertTrue(p.locator('#whatsapp-connect-state').is_visible());self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
    p.set_viewport_size({'width':1440,'height':1000})
  p.goto('http://testonly.invalid/')
  p.wait_for_function("()=>document.getElementById('whatsapp-connect-state')?.dataset.phase==='connected'")
  self.states['telegram']='qr_ready';self.failing.add('whatsapp')
  p.wait_for_function("()=>document.getElementById('whatsapp-connect-state').dataset.phase==='unavailable' && document.getElementById('telegram-connect-state').textContent==='Нужен QR'",timeout=4000)
  self.assertEqual(p.locator('#whatsapp-connect-state').text_content(),'Статус недоступен')
  self.failing.clear()
  p.wait_for_function("()=>document.getElementById('whatsapp-connect-state').dataset.phase==='connected'",timeout=4000)
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

 def test_failed_google_login_is_not_reported_as_unknown_status(self):
  self.google_phase='failed';self.page.goto('http://testonly.invalid/')
  self.page.wait_for_function("()=>document.getElementById('google-connect-state').dataset.phase==='failed'")
  self.assertEqual(self.page.locator('#google-connect-state').text_content(),'Не подключён')
  self.assertEqual(self.writes,[])

 def test_header_shows_all_connection_statuses_without_opening_menu(self):
  self.google_phase='failed';p=self.page
  for route in ['', '#/mailings', '#/connections']:
   with self.subTest(route=route):
    p.goto('http://testonly.invalid/'+route)
    p.wait_for_function("()=>document.getElementById('whatsapp-header-state')?.textContent==='WhatsApp подключён'")
    summary=p.locator('#header-connections-summary')
    self.assertTrue(summary.is_visible());self.assertIn('Google Таблицы не подключён',summary.inner_text());self.assertIn('Google Карты подключён',summary.inner_text());self.assertIn('Telegram не подключён',summary.inner_text())
    self.assertNotIn('Вход не завершён',p.locator('.header-status').inner_text());self.assertFalse(p.locator('#connections-menu').get_attribute('open'))
    p.set_viewport_size({'width':320,'height':900});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'));self.assertTrue(summary.is_visible())
    p.set_viewport_size({'width':1440,'height':1000})
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
