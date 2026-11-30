"""Connections disclosure in the full shell, with every request intercepted."""
import mimetypes
import os
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

WEB = Path(__file__).resolve().parent / 'web'
URL = 'http://workspace.test'
LONG_NAME = 'Резервный аккаунт ' + 'ОченьДлинноеИмяБезПробелов' * 5


def neighbor_style(page):
    return page.locator('#tools-toggle').evaluate('''e => {
        const s=getComputedStyle(e), r=e.getBoundingClientRect();
        const keys='display alignItems justifyContent width height padding border borderRadius color background boxShadow font transition'.split(' ');
        return [e.outerHTML, r.x, r.width, r.height, ...keys.map(key=>s[key])];
    }''')


class ConnectionsMenuBrowser(unittest.TestCase):
    def test_sidebar_disclosure_and_statuses(self):
        states = {
            'email': [dict(id='mail', email='office@example.test', phase='disconnected',
                           method='manual', session_saved=True, configured=True)],
            'telegram': [dict(id='primary', name='РепуСтар', phase='connected'),
                         dict(id='backup', label=LONG_NAME, phase='connected', restored=True)],
            'whatsapp': [],
            'vk': [dict(id='a'*32, label='Рабочий VK', phase='failed')],
        }
        failures, writes, foreign, errors = set(), [], [], []
        blocked = []
        hold = True
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            ctx = browser.new_context(viewport={'width':1440,'height':900}, service_workers='block')
            page = ctx.new_page()
            page.set_default_timeout(4500)
            page.on('pageerror', lambda error: errors.append(str(error)))

            def fixture(route, assets=WEB, pause=False):
                u = urlsplit(route.request.url)
                path = u.path
                if u.netloc!='workspace.test':
                    foreign.append(route.request.url)
                    return route.abort()
                if route.request.method!='GET':
                    writes.append((route.request.method,path))
                    return route.abort()
                match = re.fullmatch(r'/api/account-connections/(email|telegram|whatsapp|vk)/accounts(?:/[^/]+/status)?',path)
                if match:
                    provider = match[1]
                    if pause and hold and provider=='email':
                        blocked.append(route)
                        return
                    if provider in failures:
                        return route.fulfill(status=503,json={})
                    if path.endswith('/status'):
                        return route.fulfill(json=states[provider][0])
                    return route.fulfill(json={'accounts':states[provider]})
                if path in ('/api/google/auth/status','/api/google-maps/auth/status'):
                    return route.fulfill(json={'phase':'disconnected'})
                if path=='/api/jobs':
                    return route.fulfill(json=[])
                if path=='/api/contact-refresh':
                    return route.fulfill(json={})
                if path.startswith('/api/'):
                    foreign.append(path)
                    return route.abort()
                relative = 'simple-parser.html' if path in ('/','/connections/email') else path.strip('/')
                asset = (assets/relative) if (assets/relative).is_file() else WEB/relative
                if not asset.is_file():
                    return route.fulfill(status=404)
                mime = {'.js':'text/javascript','.css':'text/css','.html':'text/html'}.get(asset.suffix)
                return route.fulfill(body=asset.read_bytes(),content_type=mime or mimetypes.guess_type(relative)[0] or 'application/octet-stream')

            page.route('**/*',lambda r: fixture(r,pause=True))
            page.goto(URL+'/',wait_until='domcontentloaded')
            toggle = page.locator('#connections-toggle')
            menu = page.locator('#connection-actions')
            button = lambda service: page.locator(f'#{service}-account-connect')
            statuses = lambda service: page.locator(f'#{service}-account-service .aw-menu-status')
            expect(menu).to_be_hidden()
            toggle.click()
            expect(toggle).to_have_attribute('aria-expanded','true')
            expect(statuses('email')).to_have_text('Загружается…')
            expect(statuses('telegram')).to_have_text(['Подключён','Нужна проверка'])
            expect(statuses('whatsapp')).to_have_text('Не подключён')
            expect(statuses('vk')).to_have_text('Ошибка входа')
            expect(button('whatsapp')).to_have_text('Подключить')
            expect(button('telegram')).to_have_text('Настроить')
            expect(menu.locator('.source-logo')).to_have_count(5)
            expect(menu.locator('button')).to_have_count(4)
            assert blocked, 'Email response was not held for the loading assertion'
            hold = False
            for route in blocked:
                route.fulfill(json={'accounts':states['email']})
            expect(statuses('email')).to_have_text('Нужна проверка')
            expect(button('email')).to_have_text('Проверить')

            page.locator('.sidebar-heading').click()
            expect(menu).to_be_hidden()
            expect(toggle).to_have_attribute('aria-expanded','false')
            toggle.focus()
            page.keyboard.press('Space')
            expect(menu).to_be_visible()
            page.keyboard.press('Tab')
            expect(button('email')).to_be_focused()
            assert button('email').evaluate("e=>e.matches(':focus-visible') && getComputedStyle(e).outlineStyle==='solid'")
            size = button('email').bounding_box()
            states['email'][0]['phase'] = 'checking'
            expect(statuses('email')).to_have_text('Проверяется')
            expect(button('email')).to_have_text('Открыть')
            expect(button('email')).to_be_focused()
            assert button('email').bounding_box()==size
            page.keyboard.press('Escape')
            expect(toggle).to_be_focused()
            expect(menu).to_be_hidden()
            page.keyboard.press('Enter')
            expect(menu).to_be_visible()
            page.locator('#tools-toggle').click()
            expect(menu).to_be_hidden()
            expect(page.locator('#header-actions')).to_be_visible()
            toggle.click()
            expect(page.locator('#header-actions')).to_be_hidden()

            baseline = os.getenv('CONNECTIONS_BASELINE')
            if baseline:
                before = ctx.new_page()
                before.route('**/*',lambda r: fixture(r,Path(baseline)))
                before.goto(URL+'/')
                before.locator('#tools-toggle').wait_for(state='visible')
                for width in [1440,390,320]:
                    before.set_viewport_size({'width':width,'height':900})
                    page.set_viewport_size({'width':width,'height':900})
                    assert neighbor_style(before)==neighbor_style(page), width
                before.close()
            captures = os.getenv('CONNECTIONS_SCREENSHOTS')
            for width in [1440,390,320]:
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                assert menu.evaluate('''e=>[...e.querySelectorAll('.aw-menu-service,.aw-menu-action')].every(n=>{
                    const r=n.getBoundingClientRect(), p=e.getBoundingClientRect();
                    return r.width>0 && r.left>=p.left && r.right<=p.right && r.right<=innerWidth && n.scrollWidth<=n.clientWidth;
                })'''), width
                name = menu.get_by_text(LONG_NAME,exact=True)
                assert name.evaluate("e=>e.scrollWidth>e.clientWidth && getComputedStyle(e).textOverflow==='ellipsis'")
                if captures and width in [1440,320]:
                    page.locator('#connections-menu').screenshot(path=Path(captures)/f'connections-{width}.png', animations='disabled')

            failures.add('telegram')
            expect(statuses('telegram')).to_have_text(['Статус недоступен'])
            failures.remove('telegram')
            expect(statuses('telegram')).to_have_text(['Подключён','Нужна проверка'])
            button('email').click()
            expect(page).to_have_url(URL+'/connections/email')
            expect(page.locator('#account-connections')).to_be_visible()
            assert not (writes or foreign or errors), (writes,foreign,errors)
            ctx.close()
            browser.close()
