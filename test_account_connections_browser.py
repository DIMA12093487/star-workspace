"""TESTONLY browser flow: intercepted services, no live auth/messages."""
import base64,unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9mkAAAAASUVORK5CYII=')
class Browser(unittest.TestCase):
 def test_explicit_qr_password_and_separate_page(self):
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True);page=browser.new_page(viewport={'width':1440,'height':950});page.set_default_timeout(2500);errors=[];writes=[];states={p:'disconnected' for p in ['telegram','whatsapp']};page.on('pageerror',lambda e:errors.append(str(e)))
   def route(r):
    path=urlsplit(r.request.url).path
    if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
    if path in ['/simple-parser.js','/simple-parser.css']:return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
    if path=='/api/jobs':return r.fulfill(json=[])
    if path=='/api/google/auth/status':return r.fulfill(json={'phase':'disconnected','connected':False})
    if path.startswith('/api/account-connections/'):
     provider,action=path.split('/')[-2:]
     if r.request.method=='POST':
      writes.append((provider,action));states[provider]='password_required' if action=='start' and provider=='telegram' else 'qr_ready' if action=='start' else 'connected' if action=='password' else 'disconnected'
     if action=='qr.png':return r.fulfill(body=PNG,content_type='image/png')
     return r.fulfill(json={'provider':provider,'phase':states[provider],'message':'TESTONLY fixture status','username':'fixture_owner' if states[provider]=='connected' else '', 'outbound_allowed':False})
    return r.fulfill(status=404,json={})
   page.route('**/*',route);page.goto('http://127.0.0.1:9968/');page.locator('#connections-toggle').click();self.assertTrue(page.locator('#telegram-account-connect').is_enabled());self.assertTrue(page.locator('#whatsapp-account-connect').is_enabled());page.locator('#telegram-account-connect').click();page.locator('#account-connections').wait_for(state='visible');self.assertIn('#/connections',page.url);self.assertEqual(writes,[]);page.locator('#telegram-account-start').click();page.locator('#telegram-account-password').wait_for(state='visible');page.locator('#telegram-account-password').fill('TESTONLY_NOT_A_REAL_PASSWORD');page.locator('#telegram-account-password-submit').click();page.wait_for_function("()=>document.getElementById('telegram-account-phase').textContent.includes('Подключён')");self.assertEqual(page.locator('#telegram-account-password').input_value(),'');self.assertNotIn('TESTONLY_NOT_A_REAL_PASSWORD',page.evaluate('JSON.stringify(localStorage)'));self.assertEqual(writes,[('telegram','start'),('telegram','password')]);page.locator('#whatsapp-account-start').click();page.locator('#whatsapp-account-qr').wait_for(state='visible');page.set_viewport_size({'width':320,'height':850});self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth'));page.locator('#account-connections-back').click();page.locator('#tools-toggle').wait_for(state='visible');self.assertEqual(errors,[]);browser.close()
if __name__=='__main__':unittest.main()
