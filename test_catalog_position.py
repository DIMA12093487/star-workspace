"""TESTONLY catalog expand action belongs below-right of niches."""
import unittest,json
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
class CatalogPosition(unittest.TestCase):
 def test_below_right_and_labels(self):
  with sync_playwright() as p:
   b=p.chromium.launch(channel='chrome',headless=True)
   try:
    page=b.new_page()
    def route(r):
     path=r.request.url.split('8898',1)[-1].split('?',1)[0]
     if path=='/api/jobs':r.fulfill(status=200,content_type='application/json',body='[]');return
     f='simple-parser.html' if path=='/' else path.lstrip('/')
     if f not in ('simple-parser.html','simple-parser.js','simple-parser.css'):r.abort();return
     r.fulfill(status=200,content_type={'html':'text/html','css':'text/css','js':'text/javascript'}[f.rsplit('.',1)[1]],body=(ROOT/'web'/f).read_text(encoding='utf-8'))
    page.route('**/*',route);page.goto('http://127.0.0.1:8898')
    for width in (320,1440):
     page.set_viewport_size({'width':width,'height':1100})
     for opened,label in ((False,'Развернуть'),(True,'Свернуть')):
      btn=page.locator('#catalog-toggle');self.assertEqual(btn.inner_text(),label)
      a=btn.bounding_box();n=page.locator('#niche-presets').bounding_box()
      self.assertGreaterEqual(a['y'],n['y']+n['height']-1);self.assertAlmostEqual(a['x']+a['width'],n['x']+n['width'],delta=2)
      self.assertEqual(btn.get_attribute('aria-expanded'),str(opened).lower());btn.click()
   finally:b.close()
if __name__=='__main__':unittest.main()
