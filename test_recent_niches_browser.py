"""Offline real Chromium acceptance: all requests intercepted, writes forbidden."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent

class RecentNiches(unittest.TestCase):
    def setUp(self):
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(channel='chrome', headless=True)
        self.page = self.browser.new_page(viewport={'width': 1440, 'height': 1000})
        self.errors, self.writes = [], []
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        def route(r):
            path = urlsplit(r.request.url).path
            if r.request.method != 'GET':
                self.writes.append(path); r.abort(); return
            if path == '/':
                r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(), content_type='text/html')
            elif path in ('/simple-parser.js', '/simple-parser.css'):
                r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(), content_type='text/javascript' if path.endswith('.js') else 'text/css')
            elif path == '/api/jobs': r.fulfill(json=[])
            elif path == '/api/google/auth/status': r.fulfill(json={'phase': 'idle'})
            elif path in ('/api/account-connections/telegram/status','/api/account-connections/whatsapp/status'): r.fulfill(json={'phase':'disconnected','outbound_allowed':False})
            else: self.errors.append('Unexpected GET '+path); r.abort()
        self.page.route('**/*', route)
        self.page.goto('http://testonly.invalid/')
        self.page.wait_for_function("!document.querySelector('#start').disabled")
    def tearDown(self):
        self.browser.close(); self.pw.stop()
    def shown(self):
        return self.page.locator('#niche-presets [data-query]').evaluate_all('ns=>ns.map(n=>n.dataset.query)')
    def add(self, q, enter=False):
        self.page.locator('#query').fill(q)
        if enter: self.page.locator('#query').press('Enter')
        else: self.page.locator('#query-add').click()
    def test_custom_catalog_dedupe_reload_and_recent_order(self):
        self.add('  TESTONLY Своя ниша  ', True)
        self.assertEqual(self.shown()[0], 'TESTONLY Своя ниша')
        self.add('testonly своя НИША')
        self.assertEqual(self.page.locator('#selected-niches button').count(), 1)
        self.page.locator('#catalog-toggle').click()
        self.assertEqual(self.shown().count('TESTONLY Своя ниша'), 1)
        self.page.locator('#catalog-shuffle').click()
        self.assertEqual(self.shown().count('TESTONLY Своя ниша'), 1)
        self.page.reload()
        self.assertEqual(self.shown()[0], 'TESTONLY Своя ниша')
        for i in range(10): self.add('TESTONLY '+str(i))
        self.assertEqual(self.shown(), ['TESTONLY '+str(i) for i in reversed(range(2,10))])
        self.page.locator('#catalog-toggle').click()
        self.assertEqual(self.shown().count('TESTONLY Своя ниша'), 1)
        self.page.locator('[data-query="TESTONLY 0"]').click() # deselect
        self.page.locator('[data-query="TESTONLY 0"]').click() # select moves to front
        self.page.locator('#catalog-toggle').click()
        self.assertEqual(self.shown()[0], 'TESTONLY 0')
        self.page.reload()
        self.assertEqual(self.shown()[0], 'TESTONLY 0')
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])

    def test_draft_seed_limit_empty_and_responsive(self):
        self.page.evaluate("localStorage.setItem('repustar.simple.draft.v1',JSON.stringify({queries:['TESTONLY старый черновик'],city:'Москва'}))")
        self.page.reload()
        self.assertEqual(self.shown()[0], 'TESTONLY старый черновик')
        self.page.locator('#clear-niches').click()
        self.assertEqual(self.page.locator('#selected-niche-count').inner_text(), 'Любая ниша')
        for i in range(20): self.add('TESTONLY лимит '+str(i))
        self.add('TESTONLY лишняя')
        self.assertEqual(self.page.locator('#selected-niches button').count(), 20)
        self.assertIn('20', self.page.locator('#niche-feedback').inner_text())
        self.page.locator('#catalog-toggle').click()
        self.assertNotIn('TESTONLY лишняя', self.shown())
        self.assertIn('TESTONLY старый черновик', self.shown())
        for width in (320,390,768,1440):
            self.page.set_viewport_size({'width':width,'height':1000})
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])

    def test_submit_records_pending_without_real_network_write(self):
        self.page.add_init_script("""(() => {window.fixtureStarts=[];const original=window.fetch.bind(window);window.fetch=async(url,opts)=>{if(opts?.method==='POST'&&url==='/api/jobs'){const body=JSON.parse(opts.body);fixtureStarts.push(body);return new Response(JSON.stringify({id:'a'.repeat(32),kind:'maps',status:'completed',settings:body.settings,results:[],errors:[]}));}return original(url,opts);};})()""")
        self.page.reload()
        self.page.wait_for_function("!document.querySelector('#start').disabled")
        self.page.locator('#query').fill('TESTONLY Поиск')
        self.page.locator('#start').click()
        self.page.wait_for_function('window.fixtureStarts.length===1')
        self.assertEqual(self.shown()[0], 'TESTONLY Поиск')
        self.page.reload()
        self.assertEqual(self.shown()[0], 'TESTONLY Поиск')
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])

    def test_delete_base_custom_persists_and_readd_restores(self):
        self.page.locator('[data-query="стоматология"]').click()
        self.page.get_by_role('button', name='Удалить нишу: Стоматологии', exact=True).click(timeout=1500)
        self.assertEqual(self.page.locator('#selected-niches button').count(), 0)
        self.add('TESTONLY удалить')
        self.page.get_by_role('button', name='Удалить нишу: TESTONLY удалить', exact=True).click()
        self.page.reload()
        self.page.locator('#catalog-toggle').click()
        self.assertNotIn('стоматология', self.shown())
        self.assertNotIn('TESTONLY удалить', self.shown())
        self.assertEqual(self.page.locator('#selected-niches button').count(), 0)
        self.add(' СТОМАТОЛОГИИ ')
        self.add(' TESTONLY удалить ')
        self.add('testonly УДАЛИТЬ')
        self.assertEqual(self.shown().count('стоматология'), 1)
        self.assertEqual(self.shown().count('TESTONLY удалить'), 1)
        self.assertEqual(self.page.locator('#selected-niches button').count(), 2)
        self.page.reload()
        self.page.locator('#catalog-toggle').click()
        self.assertEqual(self.shown().count('стоматология'), 1)
        self.assertEqual(self.shown().count('TESTONLY удалить'), 1)
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])

if __name__ == '__main__': unittest.main(verbosity=2)
