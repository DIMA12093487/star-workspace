"""TESTONLY: independent Sheets/Maps badges, intercepted HTTP only."""
import unittest
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent

class GoogleHeaderStatus(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':1000});self.page.set_default_timeout(4000)
  self.states={'google':{'phase':'disconnected','connected':False},'google-maps':{'phase':'connected','connected':True}}
  self.failing=set();self.requests=Counter();self.writes=[];self.errors=[]
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if r.request.method not in ['GET','HEAD']:self.writes.append(path);return r.abort()
   self.requests[path]+=1
   if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
   file=ROOT/'web'/path.lstrip('/')
   if path.startswith(('/simple-parser.','/account-workspace.','/brand-','/fonts/')) and file.is_file():
    mime='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'image/svg+xml' if path.endswith('.svg') else 'image/png' if path.endswith('.png') else 'image/x-icon' if path.endswith('.ico') else 'font/woff2'
    return r.fulfill(body=file.read_bytes(),content_type=mime)
   for provider in self.states:
    if path=='/api/'+provider+'/auth/status':
     if provider in self.failing:return r.fulfill(status=503,json={'error':'TESTONLY'})
     return r.fulfill(json=self.states[provider])
   if path=='/api/jobs':return r.fulfill(json=[])
   if path.startswith('/api/account-connections/'):return r.fulfill(json={'accounts':[],'phase':'disconnected','outbound_allowed':False})
   self.errors.append('Unexpected request: '+path);return r.abort()
  self.page.route('**/*',route)
 def tearDown(self):self.browser.close();self.pw.stop()
 def check(self,sheets,maps):
  self.page.wait_for_function("([s,m])=>document.getElementById('google-auth-status')?.textContent===s && document.getElementById('google-maps-header-state')?.textContent===m",arg=['Google Таблицы '+sheets,'Google Карты '+maps])
 def test_independent_statuses_are_visible_on_all_routes_and_mobile(self):
  p=self.page
  for route in ['', '#/mailings', '#/connections']:
   for width in [1440,320]:
    with self.subTest(route=route,width=width):
     p.set_viewport_size({'width':width,'height':1000});p.goto('http://testonly.invalid/'+route)
     self.check('не подключён','подключён')
     for selector in ['#google-auth-status','#google-maps-header-state']:
      self.assertTrue(p.locator(selector).is_visible())
     self.assertFalse(p.locator('#connections-menu').get_attribute('open'))
     self.assertEqual(p.locator('#google-maps-header-state').get_attribute('data-phase'),'connected')
     self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

 def test_phase_matrix_and_independence_on_every_route(self):
  p=self.page
  for route in ['', '#/mailings', '#/connections']:
   p.goto('http://testonly.invalid/'+route);self.check('не подключён','подключён')
   for phase,label in [('starting','идёт вход'),('waiting','идёт вход'),('closing','завершаем вход…'),('failed','не подключён'),('disconnected','не подключён')]:
    self.states['google-maps']={'phase':phase,'connected':False};self.states['google']={'phase':'connected','connected':True}
    p.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
    self.check('подключён',label)
    self.assertEqual(p.locator('#google-auth-status').evaluate('e=>getComputedStyle(e).color'),'rgb(141, 217, 173)')
    if phase in ['starting','waiting','closing']:
     self.assertEqual(p.locator('#google-maps-header-state').evaluate('e=>getComputedStyle(e).color'),'rgb(255, 156, 172)')
   self.states['google-maps']={'phase':'connected','connected':True};self.states['google']={'phase':'disconnected','connected':False}
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])
 def test_failures_recover_independently_on_every_route(self):
  p=self.page
  for route in ['', '#/mailings', '#/connections']:
   p.goto('http://testonly.invalid/'+route);self.check('не подключён','подключён')
   self.failing.add('google-maps');self.check('не подключён','статус недоступен')
   self.failing.clear();self.states['google']={'phase':'connected','connected':True};self.failing.add('google');self.check('статус недоступен','подключён')
   self.failing.clear();self.check('подключён','подключён')
   self.states['google']={'phase':'disconnected','connected':False}
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])
 def test_one_maps_poll_loop_shared_with_login_and_bfcache_cleanup(self):
  p=self.page;p.goto('http://testonly.invalid/');self.check('не подключён','подключён')
  p.locator('#sources-toggle').click();p.locator('#provider-google').click()
  self.assertEqual(p.locator('#google-maps-login').inner_text(),'Google Карты подключены')
  before=self.requests['/api/google-maps/auth/status'];p.wait_for_timeout(2250)
  self.assertEqual(self.requests['/api/google-maps/auth/status']-before,1)
  p.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
  before=dict(self.requests);p.wait_for_timeout(2250)
  self.assertEqual(self.requests['/api/google-maps/auth/status'],before['/api/google-maps/auth/status'])
  self.assertEqual(self.requests['/api/google/auth/status'],before['/api/google/auth/status'])
  self.states['google-maps']={'phase':'disconnected','connected':False}
  p.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
  self.check('не подключён','не подключён')
  self.assertEqual(p.locator('#google-maps-login').inner_text(),'Войти в Google Карты')
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
