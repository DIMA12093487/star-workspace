"""Offline browser fixtures: intercept every request, never run a live job."""
import json
import mimetypes
import os
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
EVIDENCE = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/information-progress-evidence')

def fixture(kind='maps', stage='preparing', status='running'):
    rows = [dict(key=f'org:{i+1}', name=f'TESTONLY {i+1}', preparation_status='ready' if i < 2 else 'partial' if i < 4 else 'pending', contact_preparation=dict(complete=i < 2, sources={'https://example.com/':dict(status='unavailable', attempts=1)} if 2 <= i < 4 else {}, queue=[] if i < 4 else ['https://example.com/'])) for i in range(10)]
    return dict(id='a'*32,kind=kind,status=status,settings=dict(limit=10,city='Москва',query='TESTONLY'),results=rows,progress=dict(stage=stage,shortlisted=10,prepared=2),summary=dict(reason='preparation_budget',preparation_pending=6,preparation_resumable=True))

class InformationProgress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = sync_playwright().start()
        cls.browser = cls.p.chromium.launch(headless=True, channel='chrome')
        EVIDENCE.mkdir(parents=True, exist_ok=True)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.p.stop()
    def open_fixture(self, job, provider='yandex', width=1440):
        page=self.browser.new_page(viewport=dict(width=width,height=1000))
        self.addCleanup(page.close)
        unexpected=[]
        errors=[]
        page.on('pageerror', lambda e: errors.append(str(e)))
        def route(r):
            request=r.request
            if request.method != 'GET':
                unexpected.append(request.method+' '+request.url)
                return r.abort()
            name=urlsplit(request.url).path
            if name.startswith('/api/'):
                data=([job] if name=='/api/jobs' else job if name=='/api/jobs/'+job['id'] else dict(phase='connected',connected=True,accounts=[]))
                return r.fulfill(status=200,content_type='application/json',body=json.dumps(data))
            file=ROOT/'web'/('simple-parser.html' if name in ['/yandex-maps-parser','/google-maps-parser','/2gis-parser'] else name.lstrip('/'))
            if file.is_file():return r.fulfill(status=200,content_type=mimetypes.guess_type(str(file))[0] or 'application/octet-stream',body=file.read_bytes())
            return r.fulfill(status=404,body='fixture asset missing')
        page.route('**/*',route)
        page.goto('http://fixture.invalid/'+dict(yandex='yandex-maps-parser',google='google-maps-parser',**{'2gis':'2gis-parser'})[provider])
        page.wait_for_function("document.querySelector('#row-count').textContent === '10'")
        self.assertEqual(unexpected,[])
        self.assertEqual(errors,[])
        return page
    def test_minimal_information_phase(self):
        for provider,kind in [('yandex','maps'),('google','google_maps'),('2gis','dgis')]:
            for width in [1440,320]:
                with self.subTest(provider=provider,width=width):
                    page=self.open_fixture(fixture(kind),provider,width)
                    self.assertEqual(page.locator('#progress-label').inner_text(),'Собираем информацию')
                    self.assertEqual(page.locator('#progress-percent').inner_text(),'40%')
                    self.assertEqual(page.locator('#progress').evaluate('(e)=>e.value'),40)
                    self.assertEqual(page.locator('#source-progress progress').evaluate('(e)=>e.value'),40)
                    self.assertEqual(page.locator('#source-progress progress').get_attribute('data-phase'),'information')
                    self.assertEqual(page.locator('#progress-note').inner_text(),'')
                    self.assertFalse(page.locator('#summary').is_visible())
                    self.assertNotIn('Подготовка контактов',page.locator('body').inner_text())
                    self.assertEqual(page.locator('#progress').get_attribute('data-phase'),'information')
                    panel=page.locator('.progress-panel')
                    panel.scroll_into_view_if_needed()
                    page.screenshot(path=str(EVIDENCE/f'{provider}-{width}.png'))
                    from PIL import Image
                    image=Image.open(EVIDENCE/f'{provider}-{width}.png').convert('RGB')
                    self.assertGreater(image.tobytes().count(bytes([111,219,168])),40)
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)

    def test_console_keeps_preparation_diagnostics(self):
        job=fixture()
        job['progress'].update(qualified=10,preparation_complete=2,contacts_checking=1,preparation_processed=4,preparation_total=10)
        page=self.open_fixture(job)
        events=page.locator('#log-content').text_content().strip().splitlines()
        snapshot=json.loads(events[-1])
        self.assertEqual(snapshot['progress'].get('preparation_processed'),4)
        self.assertEqual(snapshot['progress']['qualified'],10)
        self.assertEqual(snapshot['result_diagnostics'][2]['contact_preparation']['sources'][0]['status'],'unavailable')
        self.assertFalse(snapshot['result_diagnostics'][2]['contact_preparation']['complete'])

    def test_search_pipeline_does_not_flicker_to_information(self):
        job=fixture(stage='public_contacts')
        job['progress'].update(qualified=3,contacts_checking=1,preparation_complete=2)
        page=self.open_fixture(job)
        self.assertEqual(page.locator('#progress-label').inner_text(),'Подходят 3 из 10')
        self.assertEqual(page.locator('#progress-percent').inner_text(),'30%')
        self.assertEqual(page.locator('#progress-note').inner_text(),'')
        self.assertEqual(page.locator('#progress').get_attribute('data-phase'),'search')
        job['progress']['stage']='preparing'
        page.wait_for_function("() => document.querySelector('#progress').dataset.phase === 'information'")
        self.assertEqual(page.locator('#progress-percent').inner_text(),'40%')

    def test_stop_resume_shortfall_and_source_failures_remain(self):
        for status,reason,label in [('cancelled','cancelled','Продолжить'),('partial','collection_budget','Продолжить'),('failed','source_blocked','Остановить')]:
            with self.subTest(reason=reason):
                job=fixture(status=status)
                job['settings']['limit']=20
                job['summary']['reason']=reason
                page=self.open_fixture(job)
                self.assertEqual(page.locator('#stop').inner_text(),label)
                self.assertTrue(page.locator('#summary').is_visible())
                self.assertNotIn('доподготов',page.locator('body').inner_text())
        job=fixture(status='partial')
        page=self.open_fixture(job)
        self.assertEqual(page.locator('#stop').inner_text(),'Продолжить')
        self.assertFalse(page.locator('#stop').is_disabled())
        self.assertFalse(page.locator('#summary').is_visible())
        self.assertNotIn('Подготовка не завершена',page.locator('#job-status').inner_text())

    def test_terminal_attempts_never_claim_complete_contacts(self):
        job=fixture()
        for row in job['results']:
            row['contact_preparation'].update(attempts_exhausted=True,remaining=0,complete=False)
        page=self.open_fixture(job)
        self.assertEqual(page.locator('#progress-percent').inner_text(),'100%')
        p=page.evaluate('(j)=>SimpleParser.phaseProgress(j)',job)
        self.assertEqual(p['prepared'],2)
        self.assertEqual(p['informationProcessed'],10)
        self.assertEqual(p['label'],'')

if __name__=='__main__': unittest.main(verbosity=2)
