"""TESTONLY: restore Google OAuth UI; fake service and popup, never real login."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent

class GoogleConnectBrowser(unittest.TestCase):
 def test_explicit_google_login_and_status_without_enabling_other_tools(self):
  for page_hash in ['', '#/mailings', '#/connections']:
   with self.subTest(page=page_hash):
    with sync_playwright() as pw:
     b=pw.chromium.launch(channel='chrome',headless=True)
     try:
      p=b.new_page(viewport={'width':390,'height':900});p.set_default_timeout(2500);requests=[];errors=[];started=False
      p.on('pageerror',lambda e:errors.append(str(e)))
      p.add_init_script("window.testPopups=[];window.testRedirects=[];window.open=(...args)=>{testPopups.push(args);return {opener:window,location:{replace:url=>testRedirects.push(url)},close:()=>{}}}")
      def route(r):
       nonlocal started
       path=urlsplit(r.request.url).path;requests.append((r.request.method,path))
       if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
       if path in ['/simple-parser.js','/simple-parser.css']:
        return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
       if path.startswith('/api/account-connections/') and r.request.method=='GET':return r.fulfill(json={'phase':'disconnected','message':'TESTONLY','outbound_allowed':False})
       if path=='/api/jobs':return r.fulfill(json=[])
       if path=='/api/google/auth/status':return r.fulfill(json={'phase':'connected' if started else 'disconnected','connected':started})
       if path=='/api/google/auth/start':
        self.assertEqual(r.request.method,'POST');self.assertEqual(r.request.headers.get('x-repustar-request'),'1');self.assertEqual(r.request.post_data,'{}');started=True
        return r.fulfill(json={'phase':'waiting','connected':False,'authorization_url':'https://accounts.google.com/o/oauth2/v2/auth?state=TESTONLY'})
       errors.append('Unexpected request '+path);r.abort()
      p.route('**/*',route);p.goto('http://testonly.invalid/'+page_hash)
      p.wait_for_function("()=>document.getElementById('google-auth-status').textContent==='Google не подключён'")
      self.assertFalse(any(method=='POST' for method,_ in requests));self.assertEqual(p.evaluate('testPopups.length'),0)
      p.locator('#connections-toggle').click();self.assertTrue(p.locator('#google-auth-connect').is_enabled());self.assertTrue(p.locator('#email-connect').is_disabled());self.assertTrue(p.locator('#open-mailings').is_enabled());self.assertTrue(p.locator('#telegram-bot-connect').is_disabled());self.assertTrue(p.locator('#telegram-account-connect').is_enabled());self.assertTrue(p.locator('#whatsapp-account-connect').is_enabled())
      if page_hash:
       p.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
      p.locator('#google-auth-connect').click()
      p.wait_for_function("()=>document.getElementById('google-auth-status').textContent==='Google подключён'")
      self.assertEqual(p.locator('#google-connect-state').text_content(),'Подключён');self.assertEqual(p.evaluate('testPopups.length'),1)
      self.assertEqual(p.evaluate('testRedirects'),['https://accounts.google.com/o/oauth2/v2/auth?state=TESTONLY'])
      self.assertEqual([(m,path) for m,path in requests if m!='GET'],[('POST','/api/google/auth/start')]);self.assertEqual(p.locator('#provider-google .nav-badge').text_content(),'В разработке')
      self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));self.assertEqual(errors,[])
     finally:b.close()
if __name__=='__main__':unittest.main()
