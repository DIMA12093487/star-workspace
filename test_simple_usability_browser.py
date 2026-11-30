"""Offline TESTONLY browser regressions for compact contact rendering."""
import json
from pathlib import Path
import unittest
from playwright.sync_api import sync_playwright

ROOT=Path('C:/Users/coolf/repustar-parser-panel/web')

class SimpleUsability(unittest.TestCase):
    def test_history_restores_controls_but_reload_keeps_an_unsaved_draft(self):
        source=json.loads((Path(__file__).resolve().parent/'testdata/simple-parser-public-job.json').read_text(encoding='utf-8'))
        other=json.loads(json.dumps(source));other['id']='b'*32;other['settings'].update(query='TESTONLY другой поиск',limit=10)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1040})
                def route(r):
                    from urllib.parse import urlsplit
                    path=urlsplit(r.request.url).path
                    if path=='/':r.fulfill(body=(ROOT/'simple-parser.html').read_bytes(),content_type='text/html');return
                    if path in ('/simple-parser.js','/simple-parser.css'):
                        r.fulfill(body=(ROOT/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
                    if path=='/api/jobs' and r.request.method=='GET':r.fulfill(json=[source,other]);return
                    if path=='/api/jobs/'+other['id'] and r.request.method=='GET':r.fulfill(json=other);return
                    raise AssertionError('Unexpected browser request')
                page.route('**/*',route);page.goto('http://127.0.0.1:9997/')
                page.locator('#rows tr').first.wait_for()
                self.assertEqual(page.locator('#query').input_value(),source['settings']['query'])
                self.assertFalse(page.locator('#weak-enabled').is_checked())
                page.locator('#query').fill('TESTONLY несохранённый поиск');page.reload();page.locator('#rows tr').first.wait_for()
                self.assertEqual(page.locator('#query').input_value(),'TESTONLY несохранённый поиск')
                page.locator('#history').select_option(other['id'])
                page.wait_for_function("() => document.getElementById('query').value==='TESTONLY другой поиск'")
                self.assertEqual(page.locator('#limit').input_value(),'10')
            finally:browser.close()

    def test_loaded_page_count_is_not_labelled_as_companies(self):
        html=(ROOT/'simple-parser.html').read_text(encoding='utf-8')
        self.assertIn('<span>Загружено страниц</span><strong id="count-fetched">',html)

    def test_short_contact_labels_stay_on_one_line(self):
        source=json.loads((Path(__file__).resolve().parent/'testdata/simple-parser-public-job.json').read_text(encoding='utf-8'))
        self.assertTrue(source['results'])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1040})
                def route(r):
                    from urllib.parse import urlsplit
                    path=urlsplit(r.request.url).path
                    if path=='/':r.fulfill(body=(ROOT/'simple-parser.html').read_bytes(),content_type='text/html');return
                    if path in ('/simple-parser.js','/simple-parser.css'):
                        r.fulfill(body=(ROOT/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
                    if path=='/api/jobs' and r.request.method=='GET':r.fulfill(json=[source]);return
                    raise AssertionError('Unexpected browser request')
                page.route('**/*',route);page.goto('http://127.0.0.1:9998/')
                page.locator('#rows tr').first.wait_for()
                measurements=page.locator('#rows .company-links a').evaluate_all('''nodes=>nodes.map(a=>{const range=document.createRange();range.selectNodeContents(a);return {label:a.textContent,lines:[...new Set([...range.getClientRects()].map(r=>r.y))].length}})''')
                self.assertTrue(measurements)
                self.assertTrue(all(x['lines']==1 for x in measurements),measurements)
                for width in (1440,1024,768,390,320):
                    page.set_viewport_size({'width':width,'height':1040})
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth+1'),width)
            finally:browser.close()

if __name__=='__main__':unittest.main(verbosity=2)
