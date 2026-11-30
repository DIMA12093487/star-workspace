"""Offline real Chromium UI qualification; intercept every request."""
import json,unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent

class ContactFilterBrowser(unittest.TestCase):
 def test_controls_draft_submit_reset_history_and_mobile(self):
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True)
   try:
    page=browser.new_page(viewport=dict(width=1440,height=1100));posts=[];errors=[]
    page.on('pageerror',lambda err:errors.append(str(err)))
    def route(r):
     from urllib.parse import urlsplit
     path=urlsplit(r.request.url).path
     if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
     if path in ('/simple-parser.js','/simple-parser.css') or path.startswith('/fonts/'):
      f=ROOT/'web'/path.lstrip('/')
      return r.fulfill(body=f.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'font/woff2')
     if path=='/api/jobs' and r.request.method=='GET':return r.fulfill(json=[])
     if path=='/api/google/auth/status':return r.fulfill(json=dict(connected=False))
     if path=='/api/jobs' and r.request.method=='POST':
      posts.append(r.request.post_data_json);return r.fulfill(status=409,json=dict(error='TESTONLY blocked start'))
     return r.fulfill(status=404,json=dict(error='TESTONLY no external access'))
    page.route('**/*',route);page.goto('http://127.0.0.1:9996/')
    page.locator('#phone-required').wait_for(timeout=2500)
    for key in ('phone','whatsapp','telegram','vk','email'):self.assertFalse(page.locator('#'+key+'-required').is_checked())
    self.assertFalse(page.locator('#site-enabled').is_checked())
    self.assertTrue(page.locator('#message-match').is_disabled())
    page.locator('#phone-required').check();self.assertTrue(page.locator('#message-match').is_disabled())
    for key in ('whatsapp','telegram'):page.locator('#'+key+'-required').check()
    page.locator('#site-enabled').check();page.locator('#message-match').select_option('all')
    page.locator('#query').fill('TESTONLY');page.reload()
    page.wait_for_function("() => document.querySelector('#telegram-required').checked")
    self.assertTrue(page.locator('#phone-required').is_checked());self.assertEqual(page.locator('#message-match').input_value(),'all')
    with page.expect_response(lambda response: response.url.endswith('/api/jobs') and response.request.method=='POST'):
     page.locator('#start').click()
    self.assertEqual(len(posts),1);s=posts[0]['settings']
    for key in ('phone_required','whatsapp_required','telegram_required','site_enabled'):self.assertTrue(s[key])
    self.assertEqual(s['message_match'],'all');self.assertEqual(s['site_mode'],'without');self.assertEqual(s['contact_filters_version'],1)
    # Exercise the exact history conversion used by restoreSettings.
    restored=page.evaluate("() => SimpleParser.fromJobSettings({query:'TESTONLY',city:'Москва',contact_filters_version:1,vk_required:true,message_match:'all',site_enabled:true,site_mode:'without'})")
    self.assertTrue(restored['vk_required']);self.assertTrue(restored['site_enabled'])
    page.locator('#reset-filters').click()
    page.wait_for_function("() => !document.querySelector('#phone-required').checked")
    for key in ('phone','whatsapp','telegram','vk','email'):self.assertFalse(page.locator('#'+key+'-required').is_checked())
    self.assertFalse(page.locator('#site-enabled').is_checked());self.assertEqual(page.locator('#message-match').input_value(),'any')
    for width in (1440,768,390,320):
     page.set_viewport_size(dict(width=width,height=1100))
     self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth+1'),width)
    page.set_viewport_size(dict(width=1440,height=1100))
    page.screenshot(path=str(ROOT/'scratch/contact-filters-ui.png'),full_page=True)
    self.assertEqual(errors,[])
   finally:browser.close()

 def test_history_card_can_restore_explicit_filters_without_starting_job(self):
  job=json.loads((ROOT/'testdata/simple-parser-public-job.json').read_text(encoding='utf-8'))
  job['settings'].update(contact_filters_version=1,phone_required=True,vk_required=True,message_match='all',site_enabled=True,site_mode='without')
  writes=[]
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True)
   try:
    page=browser.new_page()
    def route(r):
     from urllib.parse import urlsplit
     path=urlsplit(r.request.url).path
     if r.request.method!='GET':writes.append(path)
     if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
     if path in ('/simple-parser.js','/simple-parser.css'):return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
     if path=='/api/jobs':return r.fulfill(json=[job])
     if path=='/api/google/auth/status':return r.fulfill(json=dict(connected=False))
     return r.fulfill(status=404,json={})
    page.route('**/*',route);page.goto('http://127.0.0.1:9995/')
    page.locator('#view-history').click();page.locator('#all-history-rows .company-name').first.click()
    self.assertEqual(page.locator('#restore-search-settings').count(),1)
    page.locator('#restore-search-settings').click()
    self.assertTrue(page.locator('#phone-required').is_checked());self.assertTrue(page.locator('#vk-required').is_checked())
    self.assertTrue(page.locator('#site-enabled').is_checked());self.assertEqual(page.locator('#message-match').input_value(),'all')
    self.assertFalse(page.locator('#details').is_visible());self.assertEqual(writes,[])
   finally:browser.close()

if __name__=='__main__':unittest.main()
