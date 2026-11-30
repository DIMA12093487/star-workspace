"""TESTONLY: same-origin CSP font loading and typography across the parser."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
class Typography(unittest.TestCase):
    def test_one_loaded_local_font_for_every_parser_surface(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1050});unexpected=[];posts=[]
                def route(r):
                    req=r.request;path=urlsplit(req.url).path
                    if req.method!='GET':posts.append(path);r.abort();return
                    if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html',headers={'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; object-src 'none'; base-uri 'none'"})
                    elif path in ('/simple-parser.js','/simple-parser.css'):r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
                    elif path=='/api/jobs':r.fulfill(json=[])
                    elif path=='/api/google/auth/status':r.fulfill(json={'phase':'connected','connected':True})
                    else:unexpected.append(req.url);r.abort()
                page.route('**/*',route);page.goto('http://testonly.invalid/')
                page.wait_for_function("() => [...document.fonts].some(f=>f.family==='Golos Text'&&f.status==='loaded')",timeout=1500)
                for selector in ('body','h1','#query','#city','#start','#history-export-format','#log-copy-fallback','#log-content','table','th','#details','#mailings'):
                    family=page.locator(selector).first.evaluate('(e)=>getComputedStyle(e).fontFamily')
                    self.assertIn('Golos Text',family,selector)
                for width in (320,390,768,1024,1440):
                    page.set_viewport_size({'width':width,'height':1050})
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
                page.locator('#open-mailings').click()
                self.assertTrue(page.locator('#mailings').is_visible())
                self.assertEqual(posts,[]);self.assertEqual(unexpected,[])
            finally:browser.close()
if __name__=='__main__':unittest.main()
