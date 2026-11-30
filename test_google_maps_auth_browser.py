"""TESTONLY: offline intercepted browser; no live auth, servers or writes."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent

class GoogleMapsAuthBrowser(unittest.TestCase):
    def setUp(self):
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(channel='chrome', headless=True)
        self.page = self.browser.new_page(viewport={'width': 1440, 'height': 1000})
        self.page.set_default_timeout(2500)
        self.phase = 'disconnected'
        self.auth_posts = []
        self.status_reads = 0
        self.jobs_posts = []
        self.failure = False
        self.missing = False
        self.hold_start = False
        self.held_start = None
        self.errors = []
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        self.page.route('**/*', self.route)

    def route(self, r):
        path = urlsplit(r.request.url).path
        if path.startswith('/api/google-maps/auth/'):
            action = path.rsplit('/', 1)[1]
            if action == 'status':
                self.status_reads += 1
            else:
                self.auth_posts.append((action, r.request.post_data_json, r.request.headers))
                self.phase = 'waiting' if action == 'start' else 'disconnected'
            if self.missing:
                return r.fulfill(status=404, body='TESTONLY endpoint missing')
            if self.hold_start and action == 'start':
                self.held_start = r
                return
            if self.failure:
                return r.fulfill(status=409, json={'error': 'TESTONLY поиск уже идёт'})
            return r.fulfill(json={'phase': self.phase, 'connected': self.phase == 'connected', 'message': ''})
        if r.request.method != 'GET':
            self.jobs_posts.append(path)
            return r.fulfill(json={})
        if path == '/api/jobs':
            return r.fulfill(json=[])
        if path == '/api/google/auth/status' or path.startswith('/api/account-connections/'):
            return r.fulfill(json={'phase': 'disconnected', 'connected': False})
        file = ROOT / 'web' / ('simple-parser.html' if path == '/' else path[1:])
        if file.is_file():
            kind = 'text/html' if path == '/' else 'text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'application/octet-stream'
            return r.fulfill(body=file.read_bytes(), content_type=kind)
        return r.fulfill(status=404, body='TESTONLY missing')

    def tearDown(self):
        self.browser.close()
        self.pw.stop()

    def choose(self, source):
        self.page.locator('#sources-toggle').click()
        self.page.locator('#provider-' + source).click()

    def open_google(self):
        self.page.goto('http://testonly.invalid/')
        self.choose('google')

    def test_mandatory_login_right_of_start_only_for_google_without_auto_start(self):
        p = self.page
        p.goto('http://testonly.invalid/')
        self.assertTrue(p.locator('#google-maps-login').is_hidden())
        self.assertTrue(p.locator('#start').is_enabled())
        self.choose('google')
        login = p.get_by_role('button', name='Войти в Google Карты', exact=True)
        self.assertTrue(login.is_visible())
        a, b = p.locator('#start').bounding_box(), login.bounding_box()
        self.assertLess(a['x'] + a['width'], b['x'] + 1)
        self.assertEqual(a['y'], b['y'])
        self.assertLess(b['x'] + b['width'], p.locator('#stop').bounding_box()['x'] + 1)
        self.assertTrue(p.locator('#start').is_disabled())
        p.locator('#settings').evaluate('(e)=>e.requestSubmit()')
        p.wait_for_timeout(100)
        self.assertEqual(self.jobs_posts, [])
        self.assertEqual(self.auth_posts, [])
        self.assertEqual(len(p.context.pages), 1)
        self.assertEqual(self.errors, [])

    def test_explicit_login_waits_then_passive_poll_connects_without_resetting_filters(self):
        p = self.page
        self.open_google()
        p.locator('#city').fill('Казань')
        p.locator('#google-maps-login').click()
        p.get_by_role('button', name='Завершите вход', exact=True).wait_for()
        self.assertTrue(p.locator('#start').is_disabled())
        self.assertEqual(len(self.auth_posts), 1)
        action, data, headers = self.auth_posts[0]
        self.assertEqual((action, data), ('start', {}))
        self.assertEqual(headers.get('x-repustar-request'), '1')
        self.assertEqual(headers.get('origin'), 'http://testonly.invalid')
        self.assertEqual(headers.get('content-type'), 'application/json')
        self.phase = 'connected'
        p.get_by_role('button', name='Google Карты подключены', exact=True).wait_for(timeout=5000)
        self.assertTrue(p.locator('#start').is_enabled())
        self.assertEqual(p.locator('#city').input_value(), 'Казань')
        p.locator('#reset-filters').click()
        self.assertTrue(p.locator('#start').is_enabled())
        self.assertEqual(p.locator('#city').input_value(), '')
        self.choose('yandex')
        self.assertTrue(p.locator('#google-maps-login').is_hidden())
        self.assertTrue(p.locator('#start').is_enabled())
        self.choose('google')
        self.assertEqual(len(self.auth_posts), 1)
        self.assertEqual(len(p.context.pages), 1)
        self.assertEqual(self.errors, [])

    def test_pagehide_stops_polling_bfcache_resumes_one_passive_loop(self):
        p = self.page
        self.open_google()
        self.assertGreater(self.status_reads, 0)
        p.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
        reads = self.status_reads
        p.wait_for_timeout(2300)
        self.assertEqual(self.status_reads, reads)
        self.phase = 'connected'
        p.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        p.get_by_role('button', name='Google Карты подключены', exact=True).wait_for()
        self.assertTrue(p.locator('#start').is_enabled())
        reads = self.status_reads
        p.wait_for_timeout(2300)
        self.assertEqual(self.status_reads, reads + 1)
        self.assertEqual(self.auth_posts, [])
        self.assertEqual(self.errors, [])

    def test_mobile_buttons_wrap_without_overflow_or_hidden_stop(self):
        self.open_google()
        p = self.page
        for width in [320, 390, 768]:
            p.set_viewport_size({'width': width, 'height': 1000})
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
            for selector in ['#start', '#google-maps-login', '#stop']:
                box = p.locator(selector).bounding_box()
                self.assertGreaterEqual(box['x'], 0)
                self.assertLessEqual(box['x'] + box['width'], width)
        self.assertEqual(self.auth_posts, [])

    def test_missing_backend_has_visible_deployment_error_on_load_and_explicit_click(self):
        self.missing = True
        self.open_google()
        p = self.page
        status = p.locator('#google-maps-auth-status')
        status.wait_for()
        self.assertEqual(status.inner_text(), 'Вход временно недоступен — обновляется сервер')
        self.assertTrue(p.locator('#start').is_disabled())
        self.assertEqual(self.auth_posts, [])
        p.locator('#google-maps-login').click()
        p.wait_for_timeout(150)
        self.assertEqual(len(self.auth_posts), 1)
        self.assertEqual(status.inner_text(), 'Вход временно недоступен — обновляется сервер')
        self.assertTrue(p.locator('#start').is_disabled())
        self.choose('yandex')
        self.assertTrue(status.is_hidden())
        self.assertTrue(p.locator('#start').is_enabled())
        self.assertEqual(self.errors, [])

    def test_start_timeout_reenables_retry_without_duplicate_start(self):
        self.page.clock.install()
        self.hold_start = True
        self.open_google()
        p = self.page
        p.locator('#google-maps-login').click()
        p.wait_for_timeout(100)
        self.assertIsNotNone(self.held_start)
        self.assertTrue(p.locator('#google-maps-login').is_disabled())
        p.clock.fast_forward(15001)
        p.wait_for_function("()=>document.querySelector('#google-maps-auth-status').textContent==='Время ожидания входа истекло'")
        self.assertTrue(p.locator('#google-maps-login').is_enabled())
        self.assertTrue(p.locator('#start').is_disabled())
        self.assertEqual(len(self.auth_posts), 1)
        self.assertEqual(self.errors, [])
        self.held_start.abort()
        self.held_start = None

    def test_error_status_uses_far_left_own_line_without_mobile_overflow(self):
        self.missing = True
        self.open_google()
        p = self.page
        for width in [1440, 390, 320]:
            p.set_viewport_size({'width': width, 'height': 1000})
            status = p.locator('#google-maps-auth-status')
            status.wait_for()
            a = p.locator('.search-actions').bounding_box()
            b = status.bounding_box()
            self.assertAlmostEqual(a['x'], b['x'], delta=1)
            buttons = p.locator('.run-buttons').bounding_box()
            self.assertGreaterEqual(b['y'], buttons['y'] + buttons['height'])
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))

    def test_start_conflict_shows_real_error_without_connecting(self):
        self.open_google()
        p = self.page
        self.failure = True
        p.locator('#google-maps-login').click()
        p.wait_for_function("()=>document.querySelector('#google-maps-auth-status').textContent.includes('поиск уже идёт')")
        self.assertTrue(p.locator('#start').is_disabled())
        self.assertTrue(p.locator('#google-maps-login').is_enabled())
        self.assertEqual(len(self.auth_posts), 1)
        self.assertEqual(self.errors, [])

    def test_connected_status_is_passive_and_connected_button_explicitly_rechecks(self):
        self.phase = 'connected'
        self.open_google()
        p = self.page
        p.get_by_role('button', name='Google Карты подключены', exact=True).wait_for()
        self.assertEqual(self.auth_posts, [])
        self.assertTrue(p.locator('#start').is_enabled())
        p.locator('#google-maps-login').click()
        p.get_by_role('button', name='Завершите вход', exact=True).wait_for()
        self.assertEqual(len(self.auth_posts), 1)
        self.assertTrue(p.locator('#start').is_disabled())
        self.assertEqual(self.errors, [])

if __name__ == '__main__':
    unittest.main()
