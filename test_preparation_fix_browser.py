"""TESTONLY: staged assets, synthetic jobs, all requests intercepted offline."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

WEB=Path(__file__).resolve().parent/'.staging/preparation-fix/web'

class PreparationFixBrowser(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start()
  self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':1000})
  self.page.set_default_timeout(4000)
  self.errors=[];self.writes=[]
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  self.job=dict(id='33b4af46ea10453985d64067a6a0380f',kind='maps',status='partial',settings=dict(limit=10,city='Москва',query='TESTONLY'),progress=dict(stage='finished',shortlisted=10,prepared=1),summary=dict(reason='preparation_budget',preparation_pending=9),results=[dict(key='org:'+str(i),org_id=str(i),name='TESTONLY '+str(i),address='Москва, Тестовая, '+str(i),preparation_status='partial' if i else 'ready') for i in range(10)])
  def route(r):
   path=urlsplit(r.request.url).path
   if r.request.method!='GET':self.writes.append(path);return r.abort()
   if path.startswith('/api/'):
    if path=='/api/jobs':data=[self.job]
    elif path=='/api/jobs/'+self.job['id']:data=self.job
    elif path.endswith('/accounts'):data={'accounts':[]}
    else:data={'phase':'connected','connected':True,'outbound_allowed':False}
    return r.fulfill(json=data)
   asset=WEB/('simple-parser.html' if path=='/' else path.lstrip('/'))
   if asset.is_file():return r.fulfill(body=asset.read_bytes(),content_type='text/html' if asset.suffix=='.html' else 'text/javascript' if asset.suffix=='.js' else 'text/css' if asset.suffix=='.css' else 'image/svg+xml' if asset.suffix=='.svg' else 'application/octet-stream')
   self.errors.append('Unexpected request: '+path);return r.abort()
  self.page.route('**/*',route)
 def tearDown(self):
  self.browser.close();self.pw.stop()
 def open(self):
  self.page.goto('http://testonly.invalid/')
  self.page.wait_for_function('()=>document.querySelectorAll("#rows tr").length===10')
 def test_partial_full_shortlist_is_not_completed_and_explains_preparation_limit(self):
  self.open();p=self.page
  self.assertEqual(p.locator('#job-status').inner_text(),'Подготовка не завершена')
  self.assertEqual(p.locator('#stop').inner_text(),'Продолжить');self.assertTrue(p.locator('#stop').is_enabled())
  self.assertIn('готово 1 из 10',p.locator('#progress-note').inner_text())
  self.assertIn('лимит времени подготовки',p.locator('#summary').inner_text())
  for width in (320,390,1440):
   p.set_viewport_size({'width':width,'height':1000})
   self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
 def test_active_information_counts_ready_not_incomplete_attempts(self):
  self.job.update(status='running',progress=dict(stage='preparing',shortlisted=10,prepared=1));self.open()
  self.assertEqual(self.page.locator('#progress-percent').inner_text(),'100% · Собираем информацию — 10%')
  self.assertIn('проверено не полностью 9',self.page.locator('#source-progress').inner_text())
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
 def test_legacy_false_completed_is_honest_but_not_resumable(self):
  self.job.update(status='completed',summary=dict(reason='limit_reached'));self.open()
  self.assertEqual(self.page.locator('#job-status').inner_text(),'Подготовка не завершена')
  self.assertTrue(self.page.locator('#stop').is_disabled())
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

if __name__=='__main__':unittest.main()
