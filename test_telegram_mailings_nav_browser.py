"""TESTONLY Chrome: all network intercepted; no live backend or database."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32
class TelegramMailingsNavigation(unittest.TestCase):
 def test_navigation_is_local_accessible_and_preserves_active_run(self):
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True)
   try:
    p=browser.new_page(viewport={'width':1440,'height':1000});errors=[];requests=[];polls=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    job=dict(id=A,kind='maps',status='running',settings=dict(query='TESTONLY',city='Москва',limit=10),results=[dict(key='TESTONLY',org_id='123',name='TESTONLY company',phones=[],emails=[])],progress=dict(reviewed=2,accepted=1),errors=[])
    def route(r):
     path=urlsplit(r.request.url).path;requests.append((r.request.method,path))
     if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
     elif path in ['/simple-parser.js','/simple-parser.css']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
     elif path.startswith('/fonts/'):r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='font/woff2')
     elif path=='/api/google/auth/status' and r.request.method=='GET':r.fulfill(json={'connected':False})
     elif path in ['/api/account-connections/telegram/status','/api/account-connections/whatsapp/status'] and r.request.method=='GET':r.fulfill(json={'phase':'disconnected','outbound_allowed':False})
     elif path=='/api/jobs' and r.request.method=='GET':r.fulfill(json=[job])
     elif path=='/api/jobs/'+A and r.request.method=='GET':polls.append(path);r.fulfill(json=job)
     else:errors.append('Unexpected request '+str((r.request.method,path)));r.abort()
    p.route('**/*',route);p.goto('http://testonly.invalid/');p.wait_for_timeout(100)
    self.assertEqual(p.locator('#provider-tabs [role=tab]').count(),5)
    p.locator('#query').fill('TESTONLY pending');p.locator('#city').fill('Казань');p.locator('#view-history').click();p.locator('#all-history-rows input[type=checkbox]').first.check()
    draft=p.evaluate("localStorage.getItem('repustar.simple.draft.v1')")
    p.locator('#sources-toggle').click();p.locator('#provider-telegram').click()
    self.assertEqual(p.locator('#provider-telegram > span').first.text_content(),'Telegram');self.assertEqual(p.locator('#provider-telegram').get_attribute('data-provider'),'telegram')
    self.assertEqual(p.locator('#provider-telegram').get_attribute('aria-selected'),'true');self.assertEqual(p.locator('#provider-placeholder').get_attribute('aria-labelledby'),'provider-telegram')
    self.assertIn('Поиск организаций в Telegram ещё не подключён',p.locator('#provider-placeholder').inner_text());self.assertTrue(p.locator('#start').is_disabled());self.assertEqual(p.locator('#resume').count(),0) # 26.3 uses one start control.
    self.assertEqual(p.locator('#provider-tabs #open-mailings').count(),0)
    p.locator('#tools-toggle').click();self.assertEqual(p.locator('#header-actions button:disabled').count(),0)
    before=len(polls);p.wait_for_timeout(1700);self.assertGreater(len(polls),before)
    p.keyboard.press('Escape');self.assertEqual(p.evaluate('document.activeElement.id'),'tools-toggle')
    p.locator('#sources-toggle').click();p.locator('#provider-telegram').focus();p.keyboard.press('ArrowRight');self.assertEqual(p.evaluate('document.activeElement.id'),'provider-yandex');p.keyboard.press('ArrowLeft');self.assertEqual(p.evaluate('document.activeElement.id'),'provider-telegram');p.keyboard.press('Home');self.assertEqual(p.evaluate('document.activeElement.id'),'provider-yandex');p.keyboard.press('End');self.assertEqual(p.evaluate('document.activeElement.id'),'provider-telegram');p.keyboard.press('Escape')
    for source in ['google','2gis','avito','yandex']:
     p.locator('#sources-toggle').click();p.locator('#provider-'+source).click();self.assertEqual(p.locator('#provider-'+source).get_attribute('aria-selected'),'true')
    self.assertEqual(p.locator('#query').input_value(),'TESTONLY pending');self.assertEqual(p.locator('#city').input_value(),'Казань');self.assertTrue(p.locator('#all-history-rows input[type=checkbox]').first.is_checked());self.assertFalse(p.locator('#stop').is_disabled());self.assertEqual(p.locator('#view-history').get_attribute('aria-selected'),'true');self.assertEqual(p.locator('#log-content').get_attribute('data-job-id'),A)
    self.assertEqual(p.evaluate("localStorage.getItem('repustar.simple.draft.v1')"),draft)
    p.locator('#sources-toggle').click();p.locator('#provider-telegram').click();p.reload();p.wait_for_timeout(100);self.assertEqual(p.locator('#provider-telegram').get_attribute('aria-selected'),'true')
    p.locator('#sources-toggle').click();p.locator('#provider-yandex').click();self.assertEqual(p.locator('#query').input_value(),'TESTONLY pending');self.assertEqual(p.locator('#city').input_value(),'Казань')
    self.assertEqual(errors,[]);self.assertTrue(all(method=='GET' for method,path in requests));self.assertTrue(all(path.startswith('/fonts/') or path in ['/','/simple-parser.js','/simple-parser.css','/api/jobs','/api/jobs/'+A,'/api/google/auth/status','/api/account-connections/telegram/status','/api/account-connections/whatsapp/status'] for method,path in requests))
   finally:browser.close()
if __name__=='__main__':unittest.main(verbosity=2)
