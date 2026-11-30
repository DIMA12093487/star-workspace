"""TESTONLY offline UI coverage; every HTTP request is intercepted."""
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
PAIRS = [('Стоматологии','стоматология'),('Косметология','косметология'),('Медцентры','медицинский центр'),('Автосервисы','автосервис'),('Кузовной ремонт','кузовной ремонт'),('Детейлинг','детейлинг'),('Кухни на заказ','кухни на заказ'),('Окна и двери','окна и двери')]
KEY = 'repustar.simple.draft.v1'

class NichePresets(unittest.TestCase):
    def setUp(self):
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(channel='chrome', headless=True)
        self.page = self.browser.new_page(viewport={'width':1440,'height':1040})
        self.errors, self.requests = [], []
        self.page.on('pageerror', lambda e:self.errors.append(str(e)))
        self.jobs = []
        def route(r):
            path = urlsplit(r.request.url).path
            self.requests.append((r.request.method,path))
            if r.request.method != 'GET':
                self.errors.append('Unexpected write: '+path); r.abort(); return
            if path == '/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html');return
            if path in ('/simple-parser.js','/simple-parser.css'):
                r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css');return
            if path == '/api/jobs':r.fulfill(json=self.jobs);return
            for job in self.jobs:
                if path == '/api/jobs/'+job['id']:r.fulfill(json=job);return
            self.errors.append('Unexpected HTTP: '+path);r.abort()
        self.page.route('**/*',route)
    def tearDown(self):
        self.browser.close();self.pw.stop()
    def open(self):
        self.page.goto('http://testonly.invalid/')
        self.page.wait_for_function("!document.querySelector('#start').disabled")
    def selected(self):
        return self.page.locator('#niche-presets [aria-pressed=true]').evaluate_all('(nodes)=>nodes.map(n=>n.dataset.query)')
    def snapshot(self):
        return self.page.locator('#settings input,#settings select').evaluate_all("ns=>Object.fromEntries(ns.filter(n=>n.id!=='query').map(n=>[n.id,n.type==='checkbox'?n.checked:n.value]))")
    def test_chips_only_change_query_and_persist_manual_reload(self):
        self.open()
        self.assertEqual(self.page.locator('#niche-presets button').count(),8)
        self.page.locator('#city').fill('TESTONLY Казань')
        self.page.locator('#limit').select_option('50')
        self.page.locator('#rating-max').fill('3.7')
        self.page.locator('#reviews-max').fill('17')
        self.page.locator('#more-settings').evaluate('(n)=>n.open=true')
        self.page.locator('#phone-required').check()
        self.page.locator('#budget-seconds').fill('240')
        self.page.locator('#smart-search').uncheck()
        before=self.snapshot()
        for label,query in PAIRS:
            with self.subTest(label=label):
                button=self.page.locator('#niche-presets button').filter(has_text=label)
                button.click()
                self.assertEqual(button.get_attribute('type'),'button')
                self.assertEqual(self.page.locator('#query').input_value(),query)
                self.assertEqual(self.selected(),[query])
                self.assertEqual(self.snapshot(),before)
                saved=self.page.evaluate('(k)=>JSON.parse(localStorage.getItem(k))',KEY)
                self.assertEqual(saved['query'],query)
        self.page.reload();self.page.wait_for_function("!document.querySelector('#start').disabled")
        self.assertEqual(self.selected(),['окна и двери']);self.assertEqual(self.snapshot(),before)
        self.page.locator('#query').fill('TESTONLY свой запрос')
        self.assertEqual(self.selected(),[])
        self.page.locator('#query').fill('стоматология')
        self.assertEqual(self.selected(),['стоматология'])
        self.page.locator('#query').fill('TESTONLY свободный текст');self.page.reload()
        self.assertEqual(self.page.locator('#query').input_value(),'TESTONLY свободный текст')
        self.assertEqual(self.selected(),[])
        self.assertFalse(any(m=='POST' for m,p in self.requests))
        self.assertTrue(all(p in ('/','/simple-parser.js','/simple-parser.css','/api/jobs') for m,p in self.requests))
        self.assertEqual(self.errors,[])
    def test_help_and_six_responsive_widths(self):
        self.open()
        self.page.locator('#more-settings').evaluate('(n)=>n.open=true')
        help_box=self.page.locator('#smart-search-help')
        self.assertEqual(help_box.count(),1)
        self.assertFalse(help_box.evaluate('(n)=>n.open'))
        self.assertEqual(help_box.locator('summary').inner_text(),'Зачем?')
        help_box.locator('summary').click()
        self.assertTrue(help_box.evaluate('(n)=>n.open'))
        content=help_box.inner_text().lower()
        for phrase in ('шире','реально найденные','разнесённые улицы','раньше','не ослабляет фильтры','не гарантирует больше результатов','больше времени'):
            self.assertIn(phrase,content)
        for phrase in ('ai','llm','весь город'):self.assertNotIn(phrase,content)
        for width in (320,390,768,1024,1440,1680):
            with self.subTest(width=width):
                self.page.set_viewport_size({'width':width,'height':1040})
                self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth+1'))
                boxes=self.page.locator('#niche-presets button').evaluate_all('ns=>ns.map(n=>{const r=n.getBoundingClientRect();return {left:r.left,right:r.right,width:r.width,height:r.height}})')
                self.assertEqual(len(boxes),8)
                self.assertTrue(all(b['left']>=0 and b['right']<=width and b['height']>=28 for b in boxes),boxes)
                if width in (390,1440):
                    path=ROOT/'evidence'/('TESTONLY-niche-presets-'+str(width)+'.png')
                    path.parent.mkdir(exist_ok=True)
                    self.page.screenshot(path=str(path),full_page=True)
        self.assertEqual(self.errors,[])
        self.assertFalse(any(m=='POST' for m,p in self.requests))
    def test_restore_history_and_reload_sync(self):
        self.jobs=[dict(id='a'*32,kind='maps',status='completed',settings=dict(query='стоматология',city='TESTONLY город',limit=5),results=[],errors=[]),dict(id='b'*32,kind='maps',status='completed',settings=dict(query='детейлинг',city='TESTONLY город',limit=10),results=[],errors=[])]
        self.open();self.assertEqual(self.selected(),['стоматология'])
        self.page.locator('#history').select_option('b'*32)
        self.page.wait_for_function("() => document.querySelector('#query').value==='детейлинг'")
        self.assertEqual(self.selected(),['детейлинг'])
        self.page.reload();self.page.wait_for_function("!document.querySelector('#start').disabled")
        self.assertEqual(self.selected(),['детейлинг'])
        self.assertEqual(self.errors,[])
        self.assertFalse(any(m=='POST' for m,p in self.requests))

if __name__=='__main__':unittest.main(verbosity=2)
