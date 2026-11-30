"""Isolated Chromium, GET fixtures, all writes blocked."""
import json, unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
class HistoryFilters(unittest.TestCase):
 def test_bindings_selection_persistence_and_layout(self):
  with sync_playwright() as pw:
   b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1000});errors=[];writes=[]
   jobs=[dict(id='a'*32,kind='maps',status='completed',settings=dict(city='Москва',query='Мебель',limit=10),results=[dict(key='org:1',name='First',city='Москва',address='Москва, дом 1',category='Стоматология',rating=4.1,reviews=10,phones=['+79991234567'],site_present=False),dict(key='org:2',name='Second',city='Тверь',address='Тверь, дом 2',category='Мебель',rating=4.8,reviews=40,phones=[],site_present=True)])]
   original=json.dumps(jobs);p.on('pageerror',lambda e:errors.append(str(e)))
   def route(r):
    path=urlsplit(r.request.url).path
    if r.request.method!='GET':writes.append(path);r.abort();return
    if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
    elif path in ['/simple-parser.js','/simple-parser.css']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
    elif path=='/api/jobs':r.fulfill(json=jobs)
    elif path=='/api/google/auth/status':r.fulfill(json={'phase':'idle'})
    else:r.abort()
   p.route('**/*',route);p.goto('http://testonly.invalid/');p.locator('#view-history').click();self.assertEqual(p.locator('#all-history-rows tr').count(),2)
   p.locator('#history-filter-panel summary').click();p.locator('#history-select-all').click();self.assertIn('2',p.locator('#history-selected-count').inner_text())
   p.locator('#city').fill('Казань');draft=p.evaluate("localStorage.getItem('repustar.simple.draft.v1')");self.assertIsNotNone(draft)
   p.locator('#history-rating-enabled').check();self.assertEqual(p.locator('#all-history-rows tr').count(),1);self.assertIn('1',p.locator('#history-selected-count').inner_text());p.locator('#history-select-all').click();self.assertIn('0',p.locator('#history-selected-count').inner_text());p.locator('#history-select-all').click();self.assertIn('1',p.locator('#history-selected-count').inner_text())
   p.locator('#history-rating-enabled').uncheck();self.assertEqual(p.locator('#all-history-rows tr').count(),2);self.assertIn('1',p.locator('#history-selected-count').inner_text())
   p.locator('#history-city').fill('Москва');self.assertEqual(p.locator('#all-history-rows tr').count(),1)
   p.locator('#history-query').fill('мебель');p.locator('#history-query').press('Enter');self.assertEqual(p.locator('#all-history-rows tr').count(),0);self.assertTrue(p.locator('#history-empty').is_visible());self.assertIn('0',p.locator('#history-selected-count').inner_text())
   p.reload();p.locator('#view-history').click();self.assertEqual(p.locator('#all-history-rows tr').count(),0);self.assertEqual(p.evaluate("localStorage.getItem('repustar.simple.draft.v1')"),draft)
   p.locator('#history-filter-panel summary').click();p.locator('#history-reset-filters').click();self.assertEqual(p.locator('#all-history-rows tr').count(),2)
   for width in [320,1440]:
    p.set_viewport_size({'width':width,'height':1000});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));p.screenshot(path=str(ROOT/'evidence'/f'history-filters-{width}.png'),full_page=True)
   self.assertEqual(json.dumps(jobs),original);self.assertEqual(errors,[]);self.assertEqual(writes,[]);self.assertEqual(p.evaluate("[...document.querySelectorAll('[id]')].map(e=>e.id).length===new Set([...document.querySelectorAll('[id]')].map(e=>e.id)).size"),True);b.close()
if __name__=='__main__':unittest.main(verbosity=2)
