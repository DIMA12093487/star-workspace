"""TESTONLY: all GET/POST intercepted, no server or production network."""
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32
B='b'*32
class Unified(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':1100});self.errors=[];self.posts=[];self.polls=0
  self.jobs=[];self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html');return
   if path in ['/simple-parser.js','/simple-parser.css']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
   if path=='/api/jobs' and r.request.method=='POST':
    data=r.request.post_data_json;self.posts.append(data);self.jobs=[dict(id=A,status='running',kind='maps',settings=data['settings'],results=[],progress={'accepted':0},errors=[])];r.fulfill(json=self.jobs[0]);return
   if path=='/api/jobs':r.fulfill(json=self.jobs);return
   for j in self.jobs:
    if path=='/api/jobs/'+j['id']+'/cancel':j['status']='cancelled';self.posts.append({'cancel':j['id']});r.fulfill(json=j);return
    if path=='/api/jobs/'+j['id']:self.polls+=1;r.fulfill(json=j);return
   self.errors.append('Unexpected request '+path);r.abort()
  self.page.route('**/*',route)
 def tearDown(self):self.browser.close();self.pw.stop()
 def open(self):self.page.goto('http://testonly.invalid/');self.page.wait_for_timeout(120)
 def test_ranges_request_presets_and_widths(self):
  self.open();p=self.page
  self.assertEqual(p.locator('#rating-min').count(),1)
  p.locator('#query').fill('TESTONLY');p.locator('#rating-enabled').uncheck();p.locator('#reviews-min').fill('10');p.locator('#reviews-max').fill('20')
  for key in ['site-enabled','phone-required','telegram-required','whatsapp-required','email-required']:p.locator('#'+key).check()
  p.locator('#start').click();p.wait_for_timeout(100);s=self.posts[-1]['settings']
  self.assertFalse(s['rating_enabled']);self.assertTrue(s['reviews_max_enabled']);self.assertEqual(s['weak_match'],'all');self.assertEqual(s['site_mode'],'with');self.assertTrue(s['until_target']);self.assertEqual(s['budget_seconds'],600)
  for key in ['telegram_required','whatsapp_required','email_required']:self.assertTrue(s[key])
  self.assertEqual(p.locator('#niche-presets button').count(),8)
  for button in p.locator('#niche-presets button').all():button.click();self.assertEqual(p.locator('#query').input_value(),button.get_attribute('data-query'))
  p.reload();self.assertEqual(p.locator('#query').input_value(),'окна и двери')
  for w in [320,390,768,1024,1440,1680]:
   p.set_viewport_size({'width':w,'height':1100});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
   boxes=p.locator('.tabs [role=tab]').evaluate_all('ns=>ns.map(n=>n.getBoundingClientRect().top)');self.assertLess(max(boxes)-min(boxes),2)
   if w in [320,1440]:
    target=ROOT/'evidence'/f'TESTONLY-unified-{w}.png';target.parent.mkdir(exist_ok=True);p.screenshot(path=str(target),full_page=True)
  self.assertEqual(self.errors,[])
 def test_contacts_tabs_copy_and_live_history(self):
  row=dict(key='TESTONLY',name='TESTONLY Contact',phones=['+7 999 111-22-33','+7 999 111-22-33','+7 999 444-55-66'],telegram=['https://t.me/first','https://t.me/second','https://t.me/third'],whatsapp=['https://wa.me/79991112233','javascript:bad'],vk=['https://vk.com/first','https://vk.com/second'],emails=[])
  self.jobs=[dict(id=A,kind='maps',status='running',settings=dict(query='TESTONLY active',city='Москва',limit=5),progress=dict(accepted=1,fetched=4,elapsed_seconds=12,target=5,frontier_size=9),summary=dict(rejection_counts={'phone_required':2},discovery=[dict(url='https://yandex.ru/maps/',status='parsed',new_candidates=2,seed={'refinement':'TESTONLY street','token':'secret'})]),results=[row],errors=[]),dict(id=B,kind='maps',status='completed',settings=dict(query='TESTONLY history',city='Москва'),results=[dict(key='empty',name='TESTONLY empty')],summary=dict(reason='source_exhausted',accepted=0),errors=[])]
  self.open();p=self.page
  text=p.locator('#rows').inner_text()
  for label in ['1) +7','2) +7','TG2','TG3','VK2','Без Почты']:self.assertIn(label,text)
  p.locator('#rows .company-name').click();self.assertIn('TG3',p.locator('#details-body').inner_text());p.locator('#details-close').click()
  p.locator('#query').fill('TESTONLY draft');p.locator('#history').select_option(B);p.wait_for_timeout(100);self.assertEqual(p.locator('#query').input_value(),'TESTONLY history');p.locator('#query').fill('TESTONLY draft')
  for label in ['Без номера','Без TG','Без WA','Без VK','Без Почты']:self.assertIn(label,p.locator('#rows').inner_text())
  p.locator('#view-history').click();self.assertFalse(p.locator('#all-history').is_hidden());p.locator('#view-history').press('ArrowRight');self.assertEqual(p.locator('#view-console').get_attribute('aria-selected'),'true');self.assertTrue(p.locator('#console').is_visible())
  before=self.polls;p.wait_for_timeout(1750);self.assertGreater(self.polls,before);self.assertEqual(p.locator('#query').input_value(),'TESTONLY draft')
  p.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.TESTONLYcopy=text}}})")
  p.locator('#copy-log').click();p.wait_for_timeout(100);log=p.evaluate('window.TESTONLYcopy');self.assertIn('settings',log);self.assertIn('summary',log);self.assertIn('rejection_counts',log);self.assertNotIn('secret',log);self.assertNotIn('token',log)
  p.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw Error('denied')}}");p.locator('#copy-log').click();self.assertTrue(p.locator('#log-copy-fallback').is_visible())
  p.locator('#stop').click();p.wait_for_timeout(150);self.assertEqual(self.posts[-1],{'cancel':A});p.reload();p.locator('#view-console').click();self.assertIn('summary',p.locator('#log-content').inner_text());self.assertEqual(self.errors,[])
 def test_log_can_be_downloaded_with_source_error_and_seed_provenance(self):
  self.jobs=[dict(id=A,kind='maps',status='partial',settings=dict(query='TESTONLY',city='Москва',limit=10),results=[],summary=dict(reason='discovery_cap',discovery=[dict(url='https://yandex.ru/maps/',status='unavailable',error='Unavailable',seed={'org_id':'123','refinement':'TESTONLY street','strategy':'spatially_spread','source_url':'https://yandex.ru/maps/','coordinates':[37.6,55.7]})]),errors=[])]
  self.open();p=self.page;p.locator('#view-console').click()
  self.assertEqual(p.locator('#download-log').count(),1)
  with p.expect_download() as info:p.locator('#download-log').click()
  download=info.value;content=Path(download.path()).read_text(encoding='utf-8');snapshot=json.loads(content.splitlines()[-1]);report=snapshot['summary']['discovery'][0]
  self.assertEqual(report['error'],'Unavailable');self.assertEqual(report['seed']['org_id'],'123');self.assertEqual(report['seed']['strategy'],'spatially_spread');self.assertTrue(download.suggested_filename.endswith('.log'))
 def test_target_mode_does_not_show_an_editable_fixed_pass_cap(self):
  self.open();self.page.locator('#more-settings').evaluate('(n)=>n.open=true')
  self.assertTrue(self.page.locator('#discovery-passes').is_disabled())
  self.page.locator('#until-target').uncheck()
  self.assertFalse(self.page.locator('#discovery-passes').is_disabled())
 def test_partial_goal_is_not_presented_as_completed(self):
  self.jobs=[dict(id=A,kind='maps',status='partial',settings=dict(query='TESTONLY',city='Москва',limit=10),results=[],progress=dict(accepted=0),summary=dict(reason='deadline',accepted=0,requested=10,shortfall=10),errors=[])]
  self.open()
  self.assertIn('Цель не достигнута',self.page.locator('#job-status').inner_text())
  self.assertIn('0 из 10',self.page.locator('#progress-label').inner_text())
 def test_log_allowlist_full_summary_and_urls(self):
  self.jobs=[dict(id=A,kind='maps',status='completed',settings=dict(query='TESTONLY',city='Москва',limit=5,token='SECRET'),results=[],progress=dict(last_url='https://yandex.ru/maps/?token=SECRET#cookie',last_http_status=200),summary=dict(reason='source_exhausted',shortfall=5,rejected_samples=[dict(key='TESTONLY',reason='phone_required',rating=4,source_url='https://example.com/path?api_key=SECRET',unknown='SECRET')],discovery=[dict(url='https://example.com/path?token=SECRET',status='parsed',seed={'refinement':'TESTONLY','unknown':'SECRET'})],unknown={'cookie':'SECRET'}),errors=['<html>SECRET cookie=SECRET</html>',{'code':'source_unavailable','html':'SECRET'}])]
  self.open();p=self.page;p.locator('#view-console').click();log=p.locator('#log-content').inner_text();snapshot=json.loads(log.splitlines()[-1])
  self.assertEqual(snapshot['summary']['shortfall'],5);self.assertEqual(len(snapshot['summary']['rejected_samples']),1)
  self.assertEqual(snapshot['progress']['last_url'],'https://yandex.ru/maps/');self.assertNotIn('SECRET',log);self.assertNotIn('unknown',log);self.assertNotIn('<html>',log)
  p.reload();p.locator('#view-console').click();self.assertEqual(json.loads(p.locator('#log-content').inner_text().splitlines()[-1])['summary'],snapshot['summary']);self.assertEqual(self.errors,[])
if __name__=='__main__':unittest.main(verbosity=2)
