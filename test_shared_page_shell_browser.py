"""TESTONLY shared visual shell; all APIs intercepted, no real login or writes."""
import os
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent

class SharedPageShell(unittest.TestCase):
    def test_main_mailings_and_accounts_share_chrome_and_visual_tokens(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            page = browser.new_page()
            page.set_default_timeout(3000)
            errors, writes, requests = [], [], []
            page.on('pageerror', lambda e: errors.append(str(e)))
            def route(r):
                path = urlsplit(r.request.url).path
                requests.append(path)
                if r.request.method != 'GET':
                    writes.append(path)
                    return r.fulfill(status=403, json={})
                if path == '/':
                    return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(), content_type='text/html')
                if path in ['/simple-parser.js', '/simple-parser.css']:
                    return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(), content_type='text/javascript' if path.endswith('.js') else 'text/css')
                if path == '/api/jobs': return r.fulfill(json=[])
                if path == '/api/google/auth/status': return r.fulfill(json={'phase':'disconnected', 'connected':False})
                if path.startswith('/api/account-connections/'):
                    return r.fulfill(json={'phase':'disconnected', 'message':'Вход не выполнен', 'outbound_allowed':False})
                return r.fulfill(status=404, json={})
            page.route('**/*', route)
            try:
                for width in [1440, 390, 320]:
                    page.set_viewport_size({'width':width, 'height':1000})
                    baseline = None
                    for route_path, root, panel in [('', '.app', '.panel'), ('#/mailings', '#mailings', '.workspace-panel'), ('#/connections', '#account-connections', '.account-card')]:
                        requests.clear()
                        page.goto('http://testonly.invalid/'+route_path)
                        page.locator(root).wait_for(state='visible')
                        self.assertEqual(page.locator('.app-header:visible').count(), 1, route_path)
                        self.assertEqual(page.locator('.brand h1').inner_text(), 'Я. Карты Парсер')
                        self.assertEqual(page.locator('.header-tools summary').all_text_contents(), ['ИсточникиЯндекс', 'Подключения', 'Инструменты'])
                        values = page.evaluate('''([root,panel])=>{const r=document.querySelector(root),h=document.querySelector('.app-header'),p=document.querySelector(panel),b=h.querySelector('.brand'),s=getComputedStyle(r),c=getComputedStyle(p);return {padding:s.padding,maxWidth:s.maxWidth,brandX:b.getBoundingClientRect().x,headerY:h.getBoundingClientRect().y,font:getComputedStyle(document.body).fontFamily,bodyBackground:getComputedStyle(document.body).backgroundImage,radius:c.borderRadius,background:c.backgroundColor,border:c.borderTopColor}}''', [root, panel])
                        if baseline is None: baseline = values
                        else: self.assertEqual(values, baseline, (width, route_path))
                        self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
                        page.locator('#connections-toggle').click()
                        self.assertTrue(page.locator('#telegram-account-connect').is_visible())
                        page.locator('#connections-toggle').press('Escape')
                        self.assertFalse(page.locator('#connections-menu').evaluate('(e)=>e.open'))
                        self.assertTrue(page.locator('#connections-toggle').evaluate('(e)=>e===document.activeElement'))
                        if route_path:
                            self.assertNotIn('/api/jobs', requests) if 'connections' in route_path else None
                            self.assertEqual(page.locator('.app').count(), 0)
                        folder = os.environ.get('SHELL_SCREENSHOTS')
                        if folder and width in [1440, 390]:
                            page.locator('#connections-toggle').blur()
                            page.screenshot(path=str(Path(folder)/('shell-'+('main' if not route_path else route_path[2:])+'-'+str(width)+'.png')), full_page=True)
                page.goto('http://testonly.invalid/#/mailings')
                page.locator('#mailings-template').fill('TESTONLY shared style preserved draft')
                page.locator('#connections-toggle').click()
                page.locator('#telegram-account-connect').click()
                page.locator('#account-connections').wait_for(state='visible')
                page.locator('#tools-toggle').click()
                page.locator('#open-mailings').click()
                page.locator('#mailings').wait_for(state='visible')
                self.assertEqual(page.locator('#mailings-template').input_value(), 'TESTONLY shared style preserved draft')
                page.locator('#sources-toggle').click()
                page.locator('#provider-google').click()
                page.locator('#provider-placeholder').wait_for(state='visible')
                self.assertEqual(page.locator('#source-current').inner_text(), 'Google')
                self.assertEqual(writes, [])
                self.assertEqual(errors, [])
            finally: browser.close()

if __name__ == '__main__': unittest.main()
