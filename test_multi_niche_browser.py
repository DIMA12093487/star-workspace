"""TESTONLY: no real HTTP, jobs, DB or external services."""
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
KEY='repustar.simple.draft.v1'
class MultiNiche(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':1040});self.errors=[];self.posts=[];self.jobs=[]
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   p=urlsplit(r.request.url).path
   if p=='/api/jobs':
    if r.request.method=='POST':
     body=r.request.post_data_json;self.posts.append(body)
     job=dict(id='c'*32,kind='maps',status='completed',settings=body['settings'],results=[],errors=[],summary={'reason':'source_exhausted','per_query':[{'query':q,'reviewed':1,'accepted':0,'reason':'source_exhausted','secret':'NO_LEAK'} for q in body['settings']['queries']]})
     self.jobs=[job];r.fulfill(json=job)
    else:r.fulfill(json=self.jobs)
    return
   if p in ['/','/simple-parser.js','/simple-parser.css']:
    f=ROOT/'web'/('simple-parser.html' if p=='/' else p[1:]);r.fulfill(body=f.read_bytes(),content_type='text/html' if p=='/' else 'text/javascript' if p.endswith('.js') else 'text/css');return
   if p.startswith('/fonts/'):
    r.fulfill(body=(ROOT/'web'/p[1:]).read_bytes(),content_type='font/woff2');return
   if p=='/api/google/auth/status':r.fulfill(json={'connected':False});return
   self.errors.append('Unexpected request '+p);r.abort()
  self.page.route('**/*',route)
 def tearDown(self):
  self.assertEqual(self.errors,[]);self.browser.close();self.pw.stop()
 def open(self):
  self.page.goto('http://testonly.invalid/');self.page.wait_for_function("() => !document.querySelector('#start').disabled")
 def chosen(self):return self.page.locator('[data-selected-query]').evaluate_all('(ns)=>ns.map(n=>n.dataset.selectedQuery)')
 def click(self,q):self.page.locator('[data-query="'+q+'"]').click()
 def test_toggle_remove_pins_custom_reload_pending_exact_post(self):
  self.open();self.click('стоматология');self.click('косметология');self.assertEqual(self.chosen(),['стоматология','косметология'])
  self.assertEqual(self.page.locator('[data-query][aria-pressed=true]').count(),2)
  self.page.locator('[data-pin="стоматология"]').click();self.assertEqual(self.chosen(),['стоматология','косметология'])
  self.click('стоматология');self.assertEqual(self.chosen(),['косметология']);self.click('стоматология')
  self.page.locator('[data-selected-query="косметология"]').click();self.assertEqual(self.chosen(),['стоматология'])
  for q in [' TESTONLY custom ','TESTONLY other','testonly CUSTOM']:
   self.page.locator('#query').fill(q);self.page.locator('#query').press('Enter')
  self.assertEqual(self.chosen(),['стоматология','TESTONLY custom','TESTONLY other']);self.assertEqual(self.page.locator('#query').input_value(),'')
  self.page.locator('#query').fill('TESTONLY comma, retained');self.page.locator('#query-add').click()
  self.page.locator('#query').fill('TESTONLY pending');self.page.locator('[data-limit="25"]').click();self.page.locator('#phone-required').check()
  self.assertEqual(self.posts,[]);self.page.reload();self.page.wait_for_function("() => !document.querySelector('#start').disabled")
  expected=['стоматология','TESTONLY custom','TESTONLY other','TESTONLY comma, retained'];self.assertEqual(self.chosen(),expected);self.assertEqual(self.page.locator('#query').input_value(),'TESTONLY pending')
  self.page.locator('#start').click();self.page.wait_for_function("() => !document.querySelector('#start').disabled")
  self.assertEqual(len(self.posts),1);s=self.posts[0]['settings'];self.assertEqual(s['queries'],expected+['TESTONLY pending']);self.assertEqual(s['query'],expected[0]);self.assertEqual(s['limit'],25);self.assertTrue(s['phone_required']);self.assertEqual(s['budget_seconds'],600)
  self.assertEqual(self.chosen(),expected)
 def test_empty_and_over_twenty_guards_reset(self):
  self.open();self.assertIn('Все 100',self.page.locator('#selected-niche-count').inner_text())
  self.page.locator('#start').click();self.page.wait_for_function("() => !document.querySelector('#start').disabled")
  self.assertEqual(len(self.posts),1);self.assertEqual(self.posts[0]['settings']['queries'],[]);self.assertEqual(self.posts[0]['settings']['query'],'');self.posts.clear()
  for i in range(20):
   self.page.locator('#query').fill('TESTONLY '+str(i));self.page.locator('#query-add').click()
  self.assertEqual(len(self.chosen()),20)
  self.page.locator('#query').fill('TESTONLY 20');self.page.locator('#query-add').click();self.assertEqual(len(self.chosen()),20)
  self.page.locator('#start').click();self.assertEqual(self.posts,[])
  self.click('стоматология');self.assertEqual(len(self.chosen()),20)
  self.page.locator('#query').fill('TESTONLY extra');self.page.locator('#start').click();self.assertEqual(self.posts,[])
  self.page.evaluate("document.querySelector('#settings').reset()");self.page.wait_for_timeout(30);self.assertEqual(self.chosen(),[]);self.assertEqual(self.page.locator('#query').input_value(),'')
 def test_clear_all_preserves_filters_pins_and_draft(self):
  self.open();self.click('стоматология');self.click('косметология');self.page.locator('#phone-required').check()
  self.page.locator('#clear-niches').click();self.assertEqual(self.chosen(),[])
  self.assertTrue(self.page.locator('#phone-required').is_checked());self.assertIn('Все 100',self.page.locator('#selected-niche-count').inner_text())
  self.page.reload();self.page.wait_for_function("() => !document.querySelector('#start').disabled")
  self.assertEqual(self.chosen(),[]);self.assertTrue(self.page.locator('#phone-required').is_checked())
  self.assertEqual(self.page.locator('[data-pin][aria-pressed=true]').count(),8);self.assertEqual(self.posts,[])
 def test_legacy_draft_no_passive_history_reset(self):
  self.open();self.page.evaluate('(k)=>localStorage.setItem(k,JSON.stringify({query:" TESTONLY legacy ",city:"Москва",limit:10}))',KEY)
  self.jobs=[dict(id='d'*32,kind='maps',status='completed',settings={'query':'different history'},results=[],errors=[])]
  self.page.reload();self.page.wait_for_function("() => !document.querySelector('#start').disabled")
  self.assertEqual(self.chosen(),['TESTONLY legacy']);self.assertEqual(self.page.locator('#query').input_value(),'');self.assertEqual(self.posts,[])
 def test_catalog_and_six_widths(self):
  self.open();self.click('стоматология');self.click('косметология');self.page.locator('#catalog-toggle').click()
  self.assertEqual(self.page.locator('[data-query]').count(),100);self.assertEqual(self.page.locator('[data-pin][aria-pressed=true]').count(),8)
  self.page.locator('#catalog-shuffle').click();self.assertEqual(self.page.locator('[data-query][aria-pressed=true]').count(),2)
  self.page.locator('#catalog-toggle').click();self.assertEqual(self.page.locator('[data-query]').count(),8)
  for width in [320,390,768,1024,1440,1680]:
   self.page.set_viewport_size({'width':width,'height':1040});self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width)
   self.assertTrue(self.page.locator('#query-add').is_visible())
   if width in [390,1440]:
    path=ROOT/'evidence'/('TESTONLY-multi-niche-'+str(width)+'.png');path.parent.mkdir(exist_ok=True);self.page.screenshot(path=str(path),full_page=True)
  self.assertEqual(self.posts,[])
 def test_diagnostics_queries_and_report_allowlist(self):
  self.open();self.click('стоматология');self.click('косметология');self.page.locator('#start').click();self.page.wait_for_function("() => !document.querySelector('#start').disabled")
  self.page.locator('#view-console').click();log=self.page.locator('#log-content').inner_text();snapshot=json.loads(log.splitlines()[-1])
  self.assertEqual(snapshot['settings']['queries'],['стоматология','косметология']);self.assertEqual(len(snapshot['summary']['per_query']),2);self.assertNotIn('NO_LEAK',log)
if __name__=='__main__':unittest.main(verbosity=2)
