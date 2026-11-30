"""Offline bot filter regression; every request fulfilled locally, never live IO."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
STAGE=ROOT/'.staging/telegram-bot-filter/web'
JOB=dict(id='a'*32,kind='maps',status='completed',created_at='2026-01-02T10:00:00Z',settings=dict(query='TESTONLY',city='Москва',contact_filters_version=2,telegram_bot_required=True),results=[dict(key='org:900000001',name='TESTONLY Bot',telegram=['https://t.me/Fixture_BOT'],phones=['+79990000000']),dict(key='org:900000002',name='TESTONLY Personal',telegram=['https://t.me/person_test'],social_contact_types={'https://t.me/person_test':'telegram'}),dict(key='org:900000003',name='TESTONLY Channel',telegram=['https://t.me/news_test'],social_contact_types={'https://t.me/news_test':'telegram_channel'})])
class TelegramBotFilterBrowser(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.pw.stop()
 def setUp(self):
  self.page=self.browser.new_page(viewport=dict(width=1440,height=1100));self.writes=[];self.gets=[];self.errors=[]
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if r.request.method!='GET':
    self.writes.append((path,r.request.post_data_json));return r.fulfill(status=409,json={'error':'TESTONLY intercepted'})
   self.gets.append(r.request.url)
   if path in ('/','/mailings','/yandex-maps-parser','/yandex-maps-parser/history'):return r.fulfill(body=(STAGE/'simple-parser.html').read_bytes(),content_type='text/html')
   if path.startswith('/api/'):return r.fulfill(json=[JOB] if path=='/api/jobs' else dict(items=[],accounts=[],templates=[],connected=False))
   f=STAGE/path.lstrip('/')
   if f.is_file():return r.fulfill(body=f.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'application/octet-stream')
   return r.fulfill(status=404,json={})
  self.page.route('**/*',route)
 def tearDown(self):self.page.close();self.assertEqual(self.errors,[])
 def test_search_payload_draft_reset_restore(self):
  p=self.page;p.goto('http://bot-fixture.test/')
  bot=p.locator('#telegram-bot-required');self.assertFalse(bot.is_checked());bot.check()
  self.assertFalse(p.locator('#message-match').is_disabled());p.locator('#query').fill('TESTONLY');p.reload();self.assertTrue(bot.is_checked())
  p.locator('#start').click();p.wait_for_timeout(150)
  self.assertEqual(len(self.writes),1);s=self.writes[0][1]['settings'];self.assertTrue(s['telegram_bot_required']);self.assertEqual(s['contact_filters_version'],2)
  p.locator('#reset-filters').click();self.assertFalse(bot.is_checked());self.assertTrue(p.locator('#message-match').is_disabled())
  p.locator('#view-history').click();p.locator('#all-history-rows .company-name').first.click();p.locator('#restore-search-settings').click();self.assertTrue(bot.is_checked());self.assertEqual(len(self.writes),1)
 def test_history_and_mailings_any_all_persistence_reset_and_mobile(self):
  p=self.page
  for mailing in (False,True):
   p.goto('http://bot-fixture.test/mailings' if mailing else 'http://bot-fixture.test/')
   if not mailing:p.locator('#view-history').click()
   control=lambda key:p.locator('[name="'+key+'_required"]' if mailing else '#history-'+key.replace('_','-')+'-required')
   names=lambda:p.locator('.lw-list .lw-company > strong' if mailing else '#all-history-rows .company-name').all_text_contents()
   match=p.locator('[name="message_match"]' if mailing else '#history-message-match')
   p.locator('.lw-row' if mailing else '#all-history-rows .company-name').first.wait_for()
   control('telegram_bot').check();p.wait_for_timeout(250);self.assertEqual(names(),['TESTONLY Bot'])
   self.assertIn('Telegram-бот',p.locator('.lw-list' if mailing else '#all-history-rows').inner_text())
   control('telegram').check();match.select_option('any');p.wait_for_timeout(250);self.assertEqual(set(names()),{'TESTONLY Bot','TESTONLY Personal'})
   match.select_option('all');p.wait_for_timeout(250);self.assertEqual(names(),[])
   control('telegram').uncheck();control('telegram_channel').check();p.wait_for_timeout(250);self.assertEqual(names(),[])
   control('telegram_channel').uncheck();p.wait_for_timeout(250);self.assertEqual(names(),['TESTONLY Bot'])
   p.reload();self.assertTrue(control('telegram_bot').is_checked());self.assertEqual(match.input_value(),'all')
   p.set_viewport_size(dict(width=320,height=1100));p.wait_for_timeout(350);self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'))
   (p.get_by_role('button',name='Сбросить фильтры',exact=True) if mailing else p.locator('#history-reset-filters')).click();self.assertFalse(control('telegram_bot').is_checked());self.assertTrue(match.is_disabled());p.set_viewport_size(dict(width=1440,height=1100))
  self.assertEqual(self.writes,[])
 def test_ordinary_crm_bot_filter_is_separate_and_routes_reload(self):
  p=self.page;p.goto('http://bot-fixture.test/')
  p.evaluate("() => {const root=document.createElement('section');root.id='bot-crm';document.body.append(root);window.botCrm=window.RepustarLeads.mount(document,{root});}")
  bot=p.locator('#bot-crm input[name="channels"][value="telegram_bot"]');self.assertEqual(bot.count(),1);bot.check();p.wait_for_timeout(250)
  self.assertTrue(any('/api/lead-workspace/leads?' in url and 'channels=telegram_bot' in url for url in self.gets),self.gets)
  self.assertIn('Telegram-боты',p.locator('#bot-crm .lw-channel-filter').inner_text());p.evaluate('window.botCrm.destroy()')
  p.goto('http://bot-fixture.test/mailings');p.reload();self.assertEqual(p.locator('[name="telegram_bot_required"]').count(),1);self.assertEqual(self.writes,[])
 def test_legacy_flags_do_not_revive(self):
  p=self.page;p.goto('http://bot-fixture.test/')
  p.evaluate("() => {let f={telegram_bot_required:true};localStorage.setItem('repustar.simple.draft.v1',JSON.stringify(f));localStorage.setItem('repustar.simple.history-filters.v1',JSON.stringify(f));localStorage.setItem('repustar.mailings.history-view.v1',JSON.stringify({filters:f}));}")
  p.reload();self.assertFalse(p.locator('#telegram-bot-required').is_checked());p.locator('#view-history').click();self.assertFalse(p.locator('#history-telegram-bot-required').is_checked());p.goto('http://bot-fixture.test/mailings');self.assertFalse(p.locator('[name="telegram_bot_required"]').is_checked());self.assertEqual(self.writes,[])
if __name__=='__main__':unittest.main()
