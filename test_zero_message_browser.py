"""TESTONLY: a zero-result search is explained without internal codes in the main UI."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent/'web'

class ZeroResultMessage(unittest.TestCase):
    def test_quoted_network_rejections_are_readable_and_coverage_is_not_called_complete(self):
        job={'id':'c'*32,'kind':'maps','status':'partial','settings':{'query':'TESTONLY стоматологии','city':'Москва','limit':5,'discovery_passes':1},'results':[],
             'progress':{'stage':'finished','candidates':24,'fetched':10,'accepted':0,'rejected':24},
             'summary':{'reason':'source_exhausted','accepted':0,'requested':5,'shortfall':5,
                        'limitations':['Ограниченные публичные SSR поиски; не полная выдача города и не скрытая пагинация.'],
                        'rejection_counts':{'rating_above_max':14,'no_matching_branch':6,'branches_below_min':4}},'errors':[]}
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page()
                def route(r):
                    path=urlsplit(r.request.url).path
                    if path=='/':r.fulfill(body=(ROOT/'simple-parser.html').read_bytes(),content_type='text/html');return
                    if path in ('/simple-parser.js','/simple-parser.css'):
                        r.fulfill(body=(ROOT/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
                    if path=='/api/jobs' and r.request.method=='GET':r.fulfill(json=[job]);return
                    raise AssertionError('Unexpected browser request: '+path)
                page.route('**/*',route);page.goto('http://127.0.0.1:9996/')
                page.wait_for_function("() => document.getElementById('job-status').textContent.includes('завершён')")
                text=page.locator('#summary').inner_text()
                self.assertNotIn('no_matching_branch',text);self.assertNotIn('branches_below_min',text);self.assertNotIn('SSR',text)
                console=page.locator('#console').inner_text()
                self.assertIn('филиал под условия',console);self.assertIn('минимум филиалов',console)
                self.assertEqual(text,'Проверена доступная часть выдачи')
                self.assertNotIn('источники исчерпаны',text.lower())
                self.assertTrue(page.locator('#console').is_visible())
                self.assertIn('6',page.locator('#log').inner_text())
                self.assertEqual(page.locator('#discovery-passes').input_value(),'6')
            finally:browser.close()

if __name__=='__main__':unittest.main()
