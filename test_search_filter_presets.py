import unittest
from pathlib import Path
from playwright.sync_api import sync_playwright


class SearchPresets(unittest.TestCase):
    def test_round_trip_and_delete_without_search(self):
        web = Path(__file__).parent / 'web'
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome')
            page = browser.new_page()
            page.set_default_timeout(2500)
            writes = []
            def route(r):
                filename = r.request.url.split('/')[-1].split('?')[0] or 'simple-parser.html'
                if r.request.resource_type == 'document':
                    return r.fulfill(path=web / 'simple-parser.html')
                if r.request.method != 'GET':
                    writes.append(r.request.method)
                    return r.abort()
                if (web / filename).is_file():
                    return r.fulfill(path=web / filename)
                r.fulfill(json=[])
            page.route('**/*', route)
            page.goto('http://testonly.invalid/')
            page.locator('#query').fill('Автосервис')
            page.locator('#query-add').click()
            page.locator('#city').fill('Казань')
            page.locator('#limit').fill('20')
            for key in ('rating-enabled','reviews-enabled','branches-enabled','telegram-required'):
                page.locator('#'+key).check()
            for key, value in [('rating-max','3.9'),('reviews-min','11'),('branches-max','3')]:
                page.locator('#'+key).fill(value)
            page.once('dialog', lambda d: d.accept('Казань'))
            page.locator('#filter-preset-save').click()
            page.locator('#reset-filters').click()
            page.reload()
            page.locator('#filter-presets').select_option(label='Казань')
            for key, value in [('city','Казань'),('limit','20'),('rating-max','3.9'),('reviews-min','11'),('branches-max','3')]:
                self.assertEqual(page.locator('#'+key).input_value(), value)
            self.assertTrue(page.locator('#telegram-required').is_checked())
            self.assertIn('автосервис',page.locator('#selected-niches').inner_text().lower())
            page.locator('#filter-preset-delete').click()
            page.reload()
            self.assertEqual(page.locator('#filter-presets option').count(),1)
            self.assertEqual(page.locator('#city').input_value(),'Казань')
            self.assertEqual(writes,[])
            browser.close()
