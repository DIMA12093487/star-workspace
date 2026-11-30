"""TESTONLY intercepted browser fixtures; no backend, accounts or real exports."""
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32
B='b'*32
class HistorySelection(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True);self.page=self.browser.new_page(viewport={'width':1440,'height':1050},accept_downloads=True);self.posts=[];self.errors=[];self.bad_google=False;self.polls=0
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  self.jobs=[dict(id=A,status='running',kind='maps',created_at='2026-10-22T10:00:00Z',settings=dict(query='TESTONLY live',city='Москва',limit=10),progress=dict(reviewed=20,candidates=1000,fetched=99,accepted=2,elapsed_seconds=10),results=[dict(key='one',name='Chosen One'),dict(key='no',name='Never selected')]),dict(id=B,status='cancelled',kind='maps',created_at='2026-10-21T10:00:00Z',settings=dict(query='TESTONLY stopped'),progress=dict(reviewed=3,accepted=1,elapsed_seconds=4),results=[dict(key='last',name='Last accepted')]),dict(id='c'*32,status='failed',results=[],errors=['source_unavailable'])]
  def route(r):
   path=urlsplit(r.request.url).path
   if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html');return
   if path in ['/simple-parser.js','/simple-parser.css']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
   if path=='/api/jobs':r.fulfill(json=self.jobs);return
   if path.startswith('/api/jobs/'+A+'/export/'):
    fmt=path.rsplit('/',1)[-1]
    if fmt=='google':r.fulfill(json=dict(verified=True,spreadsheet_id='FULL',spreadsheet_url='https://docs.google.com/spreadsheets/d/FULL/edit'));return
    r.fulfill(body=b'FULL CURRENT JOB',headers={'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="full.'+fmt+'"'});return
   if path=='/api/exports/selected':
    data=r.request.post_data_json;self.posts.append(data);self.assertEqual(r.request.headers['x-repustar-request'],'1')
    if data['format']=='google':r.fulfill(json=dict(verified=not self.bad_google,spreadsheet_id='TESTONLY',spreadsheet_url='https://docs.google.com/spreadsheets/d/TESTONLY/edit' if not self.bad_google else 'https://evil.example/'));return
    r.fulfill(body=b'SELECTED ONLY',headers={'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="TESTONLY-subset.'+data['format']+'"'});return
   for j in self.jobs:
    if path=='/api/jobs/'+j['id']:self.polls+=1;r.fulfill(json=j);return
   self.errors.append('Unexpected '+path);r.abort()
  self.page.route('**/*',route);self.page.clock.install(time=__import__('datetime').datetime(2026,10,22,10,0,10,tzinfo=__import__('datetime').timezone.utc));self.page.goto('http://testonly.invalid/');self.page.wait_for_timeout(100)
 def tearDown(self):self.browser.close();self.pw.stop()
 def test_selection_export_formats_polling_and_responsive(self):
  p=self.page;p.locator('#view-history').click();self.assertEqual(p.locator('.history-job').count(),3);self.assertTrue(p.locator('#history-export-download').is_disabled());p.locator('#history-export-download').dispatch_event('click');self.assertEqual(self.posts,[])
  p.locator(f'[data-job-id="{A}"] input[data-key="one"]').check();p.locator(f'[data-job-id="{B}"] input[data-key="last"]').check()
  self.assertIn('2',p.locator('#history-selected-count').inner_text());p.locator('#view-console').click();p.locator('#view-companies').click();p.locator('#view-history').click();p.clock.run_for(1700);p.wait_for_timeout(50)
  self.assertEqual(p.locator('.history-companies input:checked').count(),2);self.assertGreater(self.polls,0)
  for fmt in ['xlsx','json','csv']:
   p.locator('#history-export-format').select_option(fmt)
   with p.expect_download() as d:p.locator('#history-export-download').click()
   self.assertEqual(d.value.suggested_filename,'TESTONLY-subset.'+fmt);self.assertEqual(Path(d.value.path()).read_bytes(),b'SELECTED ONLY')
  p.locator('#history-export-format').select_option('google');p.locator('#history-export-download').click();p.wait_for_timeout(80);self.assertTrue(p.locator('#history-export-result a').is_visible());self.bad_google=True;p.locator('#history-export-download').click();p.wait_for_timeout(80);self.assertEqual(p.locator('#history-export-result a').count(),0);self.assertIn('подтвердил',p.locator('#history-export-result').inner_text())
  for payload in self.posts:self.assertEqual(payload['selection'],[dict(job_id=A,key='one'),dict(job_id=B,key='last')]);self.assertEqual(set(payload),{'format','selection'})
  for width in [320,390,768,1024,1440,1680]:
   p.set_viewport_size({'width':width,'height':1050});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
   if width in [320,1440]:
    dest=ROOT/'evidence'/f'TESTONLY-history-selected-{width}.png';dest.parent.mkdir(exist_ok=True);p.screenshot(path=str(dest),full_page=True)
  self.assertEqual(self.errors,[])
 def test_clock_freezes_terminal_and_stats_follow_live_not_selected_history(self):
  p=self.page;self.assertEqual(p.locator('#count-candidates').inner_text(),'20');self.assertEqual(p.locator('#count-accepted').inner_text(),'2');self.assertEqual(p.locator('#count-elapsed').inner_text(),'00:10');p.clock.run_for(1000);self.assertEqual(p.locator('#count-elapsed').inner_text(),'00:11')
  p.locator('#view-history').click();p.locator(f'[data-job-id="{B}"]').get_by_role('button',name='Открыть поиск',exact=True).click();p.wait_for_timeout(50);self.assertEqual(p.locator('#count-candidates').inner_text(),'20')
  self.jobs[0]['status']='cancelled';self.jobs[0]['progress']['elapsed_seconds']=12;p.clock.run_for(1800);p.wait_for_timeout(80);self.assertEqual(p.locator('#count-elapsed').inner_text(),'00:04');p.clock.run_for(5000);self.assertEqual(p.locator('#count-elapsed').inner_text(),'00:04');self.assertEqual(self.errors,[])
 def test_terminal_reload_zero_old_history_and_separate_full_export(self):
  p=self.page;self.jobs[0]['status']='completed';self.jobs[0]['progress'].update(reviewed=0,accepted=0,elapsed_seconds=0);p.reload();p.wait_for_timeout(80)
  self.assertEqual(p.locator('#count-rate').inner_text(),'0');self.assertEqual(p.locator('#count-elapsed').inner_text(),'00:00');p.clock.run_for(5000);self.assertEqual(p.locator('#count-elapsed').inner_text(),'00:00')
  for fmt in ['xlsx','json','csv']:
   p.locator('#export-format').select_option(fmt)
   with p.expect_download() as d:p.locator('#export-download').click()
   self.assertEqual(Path(d.value.path()).read_bytes(),b'FULL CURRENT JOB')
  p.locator('#export-format').select_option('google');p.locator('#export-download').click();p.wait_for_timeout(80);self.assertIn('/FULL/',p.locator('#google-export-link').get_attribute('href'));self.assertEqual(self.posts,[])
  del self.jobs[0]['progress']['reviewed'];p.reload();p.wait_for_timeout(80);self.assertEqual(p.locator('#count-candidates').inner_text(),'—');self.assertIn('старой истории',p.locator('#count-candidates').get_attribute('title'));self.assertEqual(self.errors,[])
if __name__=='__main__':unittest.main(verbosity=2)
