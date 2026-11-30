"""26.3 TESTONLY: every network request intercepted; no server/DB/live API."""
import json
import sqlite3
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32
B='b'*32
class Parser263(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':1100});self.errors=[];self.posts=[];self.jobs=[];self.polls=0
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html');return
   if path in ['/simple-parser.js','/simple-parser.css','/niche-catalog.js']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
   if path=='/api/jobs' and r.request.method=='POST':
    data=r.request.post_data_json;self.posts.append(data);j=dict(id=A,status='running',kind='maps',settings=data['settings'],results=[],errors=[]);self.jobs=[j];r.fulfill(json=j);return
   if path=='/api/jobs':r.fulfill(json=self.jobs);return
   if path=='/api/registration/check':self.posts.append(r.request.post_data_json);r.fulfill(json={'status':'not_found'});return
   for j in self.jobs:
    if path=='/api/jobs/'+j['id']+'/cancel':j['status']='cancelled';self.posts.append({'cancel':j['id']});r.fulfill(json=j);return
    if path=='/api/jobs/'+j['id']:self.polls+=1;r.fulfill(json=j);return
   self.errors.append('Unexpected request '+path);r.abort()
  self.page.route('**/*',route)
 def tearDown(self):self.browser.close();self.pw.stop()
 def open(self):self.page.goto('http://testonly.invalid/');self.page.wait_for_timeout(120)
 def test_catalog_pins_custom_goal_and_responsive(self):
  self.open();p=self.page
  self.assertEqual(p.title(),'Я. Карты Парсер · Star WorkSpace');self.assertEqual(p.locator('h1').inner_text(),'Я. Карты Парсер')
  for key in ['history','until-target','smart-search','smart-search-help','more-settings','discovery-passes','hide-networks','budget-seconds']:self.assertEqual(p.locator('#'+key).count(),0)
  self.assertEqual(p.locator('#niche-presets [data-query]').count(),8)
  p.locator('#query').fill('TESTONLY own query');p.locator('#limit').fill('263')
  p.locator('#catalog-toggle').click();self.assertEqual(p.locator('#niche-presets [data-query]').count(),100)
  queries=p.locator('#niche-presets [data-query]').evaluate_all('ns=>ns.map(n=>n.dataset.query)');self.assertEqual(len(set(queries)),100)
  p.locator('#catalog-shuffle').click();shuffled=p.locator('#niche-presets [data-query]').evaluate_all('ns=>ns.map(n=>n.dataset.query)');self.assertEqual(set(queries),set(shuffled));self.assertNotEqual(queries,shuffled)
  for width in [320,390,768,1024,1440,1680]:
   p.set_viewport_size({'width':width,'height':1100});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
  target=ROOT/'evidence'/'TESTONLY-parser263-catalog.png';target.parent.mkdir(exist_ok=True);p.screenshot(path=str(target),full_page=True)
  self.assertEqual(p.locator('#niche-presets [data-pin][aria-pressed=true]').count(),8)
  p.locator('#niche-presets [data-pin][aria-pressed=false]').first.click();self.assertIn('8',p.locator('#catalog-feedback').inner_text())
  pinned=p.locator('#niche-presets [data-pin][aria-pressed=true]').first;removed=pinned.get_attribute('data-pin');pinned.click()
  new=p.locator('#niche-presets [data-pin][aria-pressed=false]').last;added=new.get_attribute('data-pin');new.click()
  self.assertEqual(p.locator('#query').input_value(),'TESTONLY own query');self.assertEqual(self.posts,[])
  p.reload();self.assertEqual(p.locator('#niche-presets [data-query]').count(),8)
  self.assertEqual(p.locator(f'[data-pin="{added}"]').get_attribute('aria-pressed'),'true');self.assertEqual(p.locator('#limit').input_value(),'263')
  expected=p.evaluate("JSON.parse(localStorage.getItem('star.parser263.niche-pins'))");self.assertEqual(p.locator('#niche-presets [data-query]').evaluate_all('ns=>ns.map(n=>n.dataset.query)'),expected)
  p.locator('#niche-presets [data-pin][aria-pressed=true]').first.click();self.assertEqual(p.locator('#niche-presets [data-query]').count(),8);self.assertEqual(p.locator('#niche-presets [data-pin][aria-pressed=true]').count(),7)
  p.locator('[data-limit="25"]').click();self.assertEqual(p.locator('#limit').input_value(),'25');self.assertEqual(p.locator('#query').input_value(),'TESTONLY own query');self.assertEqual(self.posts,[])
  for width in [320,390,768,1024,1440,1680]:
   p.set_viewport_size({'width':width,'height':1100});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
   tops=p.locator('.tabs [role=tab]').evaluate_all('ns=>ns.map(n=>n.getBoundingClientRect().top)');self.assertLess(max(tops)-min(tops),2)
   if width in [320,1440]:
    target=ROOT/'evidence'/f'TESTONLY-parser263-{width}.png';target.parent.mkdir(exist_ok=True);p.screenshot(path=str(target),full_page=True)
  self.assertEqual(self.errors,[])
 def test_single_mode_branches_and_retained_filters(self):
  self.open();p=self.page
  p.evaluate("localStorage.setItem('repustar.simple.draft.v1',JSON.stringify({query:'TESTONLY retained',city:'Москва',limit:263,rating_enabled:true,rating_min:2,rating_max:3,reviews_enabled:true,reviews_min:4,reviews_max:7,branches_enabled:false,branches_min:2,branches_max:8,until_target:false,smart_search:false,hide_networks:true,budget_seconds:10,discovery_passes:1}))")
  p.reload();p.locator('#branches-enabled').check();self.assertEqual(p.locator('#branches-max').input_value(),'8');p.locator('#branches-min').fill('9');p.locator('#start').click();self.assertEqual(self.posts,[]);self.assertIn('филиал',p.locator('#error').inner_text())
  p.locator('#branches-enabled').uncheck();self.assertEqual(p.locator('#branches-min').input_value(),'9');p.locator('#branches-enabled').check();p.locator('#branches-max').fill('');p.locator('#limit').fill('777')
  for key in ['site-enabled','phone-required','telegram-required','whatsapp-required','email-required']:p.locator('#'+key).check()
  p.locator('#start').click();p.wait_for_timeout(100);s=self.posts[-1]['settings']
  for key in ['until_target','smart_search','ranges_mode','site_enabled','phone_required','telegram_required','whatsapp_required','email_required']:self.assertTrue(s[key],key)
  self.assertFalse(s['hide_networks']);self.assertEqual(s['budget_seconds'],600);self.assertEqual(s['discovery_passes'],6);self.assertEqual(s['limit'],777);self.assertIsNone(s['branches_max']);self.assertEqual(s['branches_min'],9)
  self.assertEqual([s[k] for k in ['rating_min','rating_max','reviews_min','reviews_max']],[2,3,4,7]);self.assertEqual(self.errors,[])
 def test_all_history_runs_selection_live_stop_contacts_and_console(self):
  row=dict(key='TESTONLY',name='TESTONLY Contact',phones=['+7 999 111-22-33','+7 999 111-22-33','+7 999 444-55-66'],telegram=['https://t.me/first','https://t.me/second'],whatsapp=[],vk=[],emails=[])
  statuses=['running','failed','cancelled','stopping','completed','partial']
  self.jobs=[dict(id=format(i+10,'032x'),kind='maps',created_at=f'2026-10-{20-i:02d}T10:00:00Z',status=status,settings=dict(query='TESTONLY '+status,city='Москва',limit=10),results=[row] if i==0 else [],summary=dict(accepted=1 if i==0 else 0,requested=10,reason='source_exhausted'),errors=['source_unavailable'] if i==1 else []) for i,status in enumerate(statuses)]
  self.jobs.append(dict(id='f'*32,kind='other',status='completed',results=[]))
  self.jobs[1:]=reversed(self.jobs[1:])
  # Isolated TESTONLY SQL fixture, never opens the application's database.
  with sqlite3.connect(':memory:') as db:
   db.execute('CREATE TABLE jobs (id TEXT, kind TEXT)')
   db.executemany('INSERT INTO jobs VALUES (?,?)',[(j['id'],j.get('kind')) for j in self.jobs])
   sql_history_count=db.execute("SELECT COUNT(*) FROM jobs WHERE kind='maps' OR kind IS NULL").fetchone()[0]
  self.open();p=self.page;p.locator('#query').fill('TESTONLY draft');p.locator('#view-history').click()
  self.assertEqual(sql_history_count,6);self.assertEqual(int(p.locator('#history-row-count').inner_text()),sql_history_count);self.assertEqual(p.locator('.history-job').count(),sql_history_count)
  cards=p.locator('.history-job').all();self.assertIn('TESTONLY running',cards[0].inner_text());self.assertIn('0 / 10',cards[1].inner_text());self.assertIn('Источник недоступен',cards[1].inner_text())
  target=ROOT/'evidence'/'TESTONLY-parser263-history.png';target.parent.mkdir(exist_ok=True);p.screenshot(path=str(target),full_page=True)
  cards[1].get_by_role('button',name='Открыть поиск',exact=True).click();p.wait_for_timeout(100);self.assertEqual(p.locator('#view-companies').get_attribute('aria-selected'),'true');self.assertEqual(p.locator('#query').input_value(),'TESTONLY draft');self.assertTrue(p.locator('#empty').is_visible())
  before=self.polls;p.wait_for_timeout(1700);self.assertGreater(self.polls,before);self.assertEqual(p.locator('#query').input_value(),'TESTONLY draft');self.assertTrue(p.locator('#empty').is_visible());p.locator('#stop').click();p.wait_for_timeout(100);self.assertEqual(self.posts[-1],{'cancel':format(10,'032x')})
  p.locator('#view-history').click();p.locator('.history-job').first.get_by_role('button',name='Открыть поиск',exact=True).click();p.wait_for_timeout(80)
  for label in ['1) +7','2) +7','TG2','Без Почты','Без WA','Без VK']:self.assertIn(label,p.locator('#rows').inner_text())
  p.locator('#rows .company-name').click();p.locator('#details-body details').filter(has=p.locator('summary',has_text='Проверить Telegram по номеру')).locator('summary').click();p.get_by_role('button',name='Проверить Telegram · +7 999 111-22-33').click();p.wait_for_timeout(80);self.assertEqual(self.posts[-1]['provider'],'telegram');p.locator('#details-close').click()
  p.locator('#view-console').click();p.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async t=>{window.TESTONLYcopy=t}}})");p.locator('#copy-log').click();p.wait_for_timeout(80);self.assertIn('summary',p.evaluate('window.TESTONLYcopy'))
  with p.expect_download() as info:p.locator('#download-log').click()
  content=Path(info.value.path()).read_text(encoding='utf-8');self.assertEqual(json.loads(content.splitlines()[-1])['event'],'current_snapshot');self.assertEqual(self.errors,[])
if __name__=='__main__':unittest.main(verbosity=2)
