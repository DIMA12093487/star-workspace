"""TEST ONLY: temporary static HTTP server and finite API fixtures."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import unittest
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32
class FinishTargetBrowser(unittest.TestCase):
 def test_resume_saved_six_without_clearing_or_automatic_post(self):
  class Quiet(SimpleHTTPRequestHandler):
   def log_message(self,*args):pass
  server=ThreadingHTTPServer(('127.0.0.1',0),partial(Quiet,directory=str(ROOT/'web')))
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
     page=browser.new_page(viewport={'width':390,'height':950});posts=[];errors=[];pending=[];reads=[]
     page.on('pageerror',lambda e:errors.append(str(e)))
     job={'id':A,'kind':'maps','status':'partial','settings':{'query':'TESTONLY','limit':10},'summary':{'reason':'collection_budget','elapsed_seconds':620},'results':[{'key':str(i),'org_id':str(i),'name':'TESTONLY '+str(i)} for i in range(6)]}
     def api(route):
      path=route.request.url.split('/api/',1)[1]
      if route.request.method=='POST':posts.append((path,route.request.post_data_json));pending.append(route);return
      reads.append(path);route.fulfill(json=[job] if path=='jobs' else job)
     page.route('**/api/**',api)
     page.goto(f'http://127.0.0.1:{server.server_port}/simple-parser.html')
     page.wait_for_function("() => document.querySelectorAll('#rows tr').length===6")
     self.assertTrue(page.locator('#resume').is_visible());self.assertTrue(page.locator('#start').is_enabled());self.assertEqual(posts,[])
     self.assertEqual(page.locator('#count-elapsed').inner_text(),'10:20');self.assertNotIn('10 минут',page.locator('#settings').inner_text())
     page.locator('#resume').click();page.wait_for_function("() => document.getElementById('resume').disabled")
     self.assertEqual(page.locator('#rows tr').count(),6);self.assertEqual(posts,[('jobs/'+A+'/resume',{})]);self.assertTrue(page.locator('#start').is_disabled())
     pending.pop().fulfill(status=404,json={'error':'TESTONLY not found'})
     page.wait_for_function("() => document.getElementById('error').textContent.includes('404')")
     self.assertEqual(page.locator('#rows tr').count(),6);self.assertTrue(page.locator('#resume').is_enabled())
     page.locator('#resume').click();page.wait_for_function("() => document.getElementById('resume').disabled")
     job['status']='running';job.update(created_at='2026-01-01T00:00:00Z',started_at='2026-01-01T00:00:00Z',resumed_at=__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),elapsed_before_resume=620);pending.pop().fulfill(json=job)
     page.wait_for_function("() => document.getElementById('resume').hidden")
     self.assertTrue(page.locator('#count-elapsed').inner_text().startswith('10:'))
     page.wait_for_timeout(1700);self.assertIn('jobs/'+A,reads)
     job['status']='completed';job['results'] += [{'key':str(i),'org_id':str(i),'name':'TESTONLY '+str(i)} for i in range(6,10)]
     page.wait_for_function("() => document.querySelectorAll('#rows tr').length===10")
     page.locator('#view-history').click();self.assertEqual(page.locator('#all-history-rows tr').count(),10)
     self.assertEqual(len(posts),2);self.assertEqual(errors,[])
     for reason in ['source_blocked','source_exhausted']:
      job['status']='partial';job['summary']['reason']=reason;job['results']=job['results'][:6]
      page.reload();page.wait_for_function("() => document.querySelectorAll('#rows tr').length===6")
      self.assertFalse(page.locator('#resume').is_visible())
     self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
    finally:browser.close()
  finally:server.shutdown();server.server_close();thread.join()
if __name__=='__main__':unittest.main(verbosity=2)
