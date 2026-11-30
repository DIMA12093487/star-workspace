"""TESTONLY: grouped header controls, responsive layout, no backend writes."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent


class HeaderPanelBrowser(unittest.TestCase):
    def test_grouped_header_responsive_navigation_and_dialog(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            errors, writes = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def route(request):
                path = urlsplit(request.request.url).path
                if request.request.method != 'GET':
                    writes.append(path)
                    return request.abort()
                if path == '/':
                    return request.fulfill(body=(ROOT / 'web/simple-parser.html').read_bytes(), content_type='text/html')
                if path in ('/simple-parser.js', '/simple-parser.css') or path.startswith('/fonts/'):
                    file = ROOT / 'web' / path.lstrip('/')
                    return request.fulfill(body=file.read_bytes(), content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'font/woff2')
                if path == '/api/jobs':
                    return request.fulfill(json=[])
                if path == '/api/google/auth/status':
                    return request.fulfill(json={'connected': False})
                return request.fulfill(status=404, json={})

            page.route('**/*', route)
            page.goto('http://127.0.0.1:9968/')
            self.assertEqual(page.locator('.header-tools > details').count(), 3)
            self.assertEqual(page.locator('#connection-actions #google-auth-connect').count(), 1)
            self.assertEqual(page.locator('#connection-actions #email-connect').count(), 1)
            self.assertEqual(page.locator('#header-actions button').count(), 1)
            self.assertEqual(page.locator('#header-actions #open-mailings').count(), 1)
            self.assertFalse(page.locator('#sources-menu').evaluate('e=>e.open'))
            self.assertEqual(page.locator('#provider-tabs button').count(), 5)
            page.locator('#query').fill('TESTONLY draft')
            for key in ['google','2gis','avito','telegram','yandex']:
                page.locator('#sources-toggle').click()
                page.locator('#provider-'+key).click()
                self.assertFalse(page.locator('#sources-menu').evaluate('e=>e.open'))
                self.assertEqual(page.evaluate('document.activeElement.id'), 'sources-toggle')
                self.assertEqual(page.locator('#provider-'+key).get_attribute('aria-selected'), 'true')
                self.assertEqual(page.locator('#provider-placeholder').is_visible(), key!='yandex')
                if key!='yandex': self.assertIn('В разработке',page.locator('#provider-placeholder').inner_text())
            self.assertEqual(page.locator('#query').input_value(),'TESTONLY draft')
            page.locator('#sources-toggle').focus()
            page.keyboard.press('Enter');page.keyboard.press('Tab')
            self.assertEqual(page.evaluate('document.activeElement.id'),'provider-yandex')
            page.keyboard.press('ArrowDown')
            self.assertEqual(page.evaluate('document.activeElement.id'),'provider-google')
            page.keyboard.press('Home');page.keyboard.press('Escape')
            self.assertEqual(page.evaluate('document.activeElement.id'),'sources-toggle')
            for width in [320,390,600,768,1024,1440]:
                page.set_viewport_size({'width':width,'height':1000})
                for toggle,menu in [('sources-toggle','sources-menu'),('connections-toggle','connections-menu'),('tools-toggle','tools-menu')]:
                    page.locator('#'+toggle).click()
                    self.assertTrue(page.locator('#'+menu).evaluate('e=>e.open'))
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
                    for button in page.locator('#'+menu+' button').all():
                        box=button.bounding_box()
                        self.assertGreaterEqual(box['height'],44)
                        self.assertGreaterEqual(box['x'],0)
                        self.assertLessEqual(box['x']+box['width'],width+1)
                        self.assertTrue(button.evaluate('e=>e.scrollWidth<=e.clientWidth+1'))
                    if menu=='tools-menu':
                        self.assertEqual(page.locator('#header-actions button:disabled').count(),0)
                        self.assertTrue(page.locator('#open-mailings').is_enabled())
                    page.keyboard.press('Escape')
            page.locator('#sources-toggle').click();page.locator('#tools-toggle').click()
            self.assertFalse(page.locator('#sources-menu').evaluate('e=>e.open'))
            page.locator('.brand').click()
            self.assertFalse(page.locator('#tools-menu').evaluate('e=>e.open'))
            self.assertEqual(errors, [])
            self.assertEqual(writes, [])


if __name__ == '__main__':
    unittest.main()
