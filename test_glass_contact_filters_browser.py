"""Offline staged frontend only: every browser request is fulfilled or aborted."""
import json
import mimetypes
import unittest
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
WEB = ROOT / '.staging/glass-polish/web'
LABELS = {'telegram': 'Telegram ЛС', 'telegram_channel': 'Telegram Канал',
          'telegram_bot': 'Telegram Бот', 'vk': 'VK ЛС', 'vk_community': 'VK Сообщество'}

class GlassContactFilters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        candidates = list((Path.home() / 'AppData/Local/ms-playwright').glob('chromium-*/chrome-win*/chrome.exe'))
        cls.browser = cls.pw.chromium.launch(headless=True, **({'executable_path': str(candidates[-1])} if candidates else {'channel': 'chrome'}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.context = self.browser.new_context(service_workers='block')
        self.writes = []
        self.errors = []
        def route(req):
            request = req.request
            path = urlparse(request.url).path
            if request.method not in ('GET', 'HEAD'):
                self.writes.append((request.method, path))
                req.abort()
            elif path.startswith('/api/'):
                data = [] if path == '/api/jobs' else {'items': [], 'connected': False, 'phase': 'disconnected', 'accounts': []}
                req.fulfill(content_type='application/json', body=json.dumps(data))
            elif request.resource_type == 'document':
                req.fulfill(content_type='text/html', body=(WEB / 'simple-parser.html').read_bytes())
            else:
                asset = WEB / Path(path).name
                if asset.is_file():
                    req.fulfill(content_type=mimetypes.guess_type(asset.name)[0] or 'application/octet-stream', body=asset.read_bytes())
                else:
                    req.abort()
        self.context.route('**/*', route)
        self.page = self.context.new_page()
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.writes, [], 'No automatic or filter-triggered writes allowed')
        self.assertEqual(self.errors, [])

    def assert_filters(self, selector):
        for key, text in LABELS.items():
            control = self.page.locator(selector.format(key=key, id=key.replace('_', '-')))
            self.assertEqual(control.count(), 1)
            label = control.locator('xpath=..')
            self.assertEqual(label.inner_text().strip(), text)
            self.assertEqual(label.locator('.contact-filter-icons').count(), 1)
            self.assertEqual(label.locator('svg').count(), 2)
            self.assertEqual(label.locator('.contact-filter-service').count(), 1)
            self.assertEqual(label.locator('.contact-filter-kind').count(), 1)
            for svg in label.locator('svg').all():
                self.assertEqual(svg.get_attribute('aria-hidden'), 'true')
                self.assertEqual(svg.get_attribute('width'), '16')
                self.assertEqual(svg.get_attribute('height'), '16')
            kind = 'robot' if key == 'telegram_bot' else 'people' if key in ('telegram_channel', 'vk_community') else 'person'
            self.assertEqual(label.locator('.contact-filter-kind').get_attribute('data-kind'), kind)
            self.assertEqual(self.page.get_by_role('checkbox', name=text, exact=True).count() >= 1, True)

    def test_search_and_history_all_sources_rehydrate_without_duplicate_icons(self):
        for path in ('/yandex-maps-parser', '/google-maps-parser', '/2gis-parser'):
            with self.subTest(path=path):
                self.page.goto('https://offline.invalid' + path)
                self.page.wait_for_selector('#history-telegram-bot-required', state='attached')
                self.assert_filters('#{id}-required')
                self.assert_filters('#history-{id}-required')
                self.page.locator('#telegram-bot-required').check()
                self.page.evaluate('''() => {for(let n=0;n<4;n++)for(const key of Object.keys(SimpleParser.contactFilterLabels))for(const prefix of ['', 'history-'])SimpleParser.decorateContactFilter(document,document.getElementById(prefix+key.replaceAll('_','-')+'-required'),key);}''')
                self.assertTrue(self.page.locator('#telegram-bot-required').is_checked())
                self.assert_filters('#{id}-required')
                self.assert_filters('#history-{id}-required')
                self.page.wait_for_timeout(350)

    def test_history_mailings_and_ordinary_crm_reload_preserve_paired_icons(self):
        self.page.goto('https://offline.invalid/mailings')
        self.page.wait_for_selector('#mailing-history-filters')
        history_selector = '#mailing-history-filters input[name="{key}_required"]'
        self.assert_filters(history_selector)
        self.page.locator(history_selector.format(key='telegram_bot')).check()
        self.page.wait_for_timeout(350)
        self.assert_filters(history_selector)
        self.page.reload()
        self.page.wait_for_selector('#mailing-history-filters')
        self.assertTrue(self.page.locator(history_selector.format(key='telegram_bot')).is_checked())
        self.assert_filters(history_selector)
        self.page.evaluate('''() => {const root=document.createElement('main');root.id='ordinary-fixture';document.body.append(root);window.fixtureCRM=RepustarLeads.mount(document,{root});}''')
        selector = '#ordinary-fixture input[name="channels"][value="{key}"]'
        self.assert_filters(selector)
        self.page.locator(selector.format(key='vk_community')).check()
        self.page.wait_for_timeout(350)
        self.page.evaluate('fixtureCRM.reload()')
        self.assertTrue(self.page.locator(selector.format(key='vk_community')).is_checked())
        self.assert_filters(selector)
        self.page.evaluate('fixtureCRM.destroy()')

if __name__ == '__main__':
    unittest.main()
