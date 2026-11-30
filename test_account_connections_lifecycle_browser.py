"""Offline regressions: hung authentication actions and cached page restoration."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent

class AccountLifecycle(unittest.TestCase):
    def setUp(self):
        self.pw=sync_playwright().start()
        self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
        self.page=self.browser.new_page()
        self.page.set_default_timeout(1800)
        self.states={'telegram':'disconnected','whatsapp':'disconnected'}
        self.pending=[]
        self.writes=[]
        self.errors=[]
        self.page.on('pageerror',lambda e:self.errors.append(str(e)))
        def route(r):
            path=urlsplit(r.request.url).path
            if path=='/':return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
            if path in ['/simple-parser.js','/simple-parser.css']:
                return r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
            if path=='/api/google/auth/status':return r.fulfill(json={'phase':'disconnected','connected':False})
            if path.startswith('/api/account-connections/'):
                provider,action=path.split('/')[-2:]
                if r.request.method=='POST':
                    self.writes.append((provider,action))
                    if action=='start':
                        self.pending.append(r)
                        return
                    if action=='cancel':self.states[provider]='disconnected'
                return r.fulfill(json={'phase':self.states[provider],'message':'TESTONLY fixture state','outbound_allowed':False})
            return r.fulfill(status=404,json={})
        self.page.route('**/*',route)

    def tearDown(self):
        for route in self.pending:
            try: route.abort()
            except Exception: pass
        self.page.wait_for_timeout(25)
        self.browser.close()
        self.pw.stop()

    def open(self):
        self.page.goto('http://testonly.invalid/#/connections')
        self.page.wait_for_function("()=>document.getElementById('telegram-account-message').textContent==='TESTONLY fixture state'")

    def test_cancel_is_available_while_start_response_is_pending(self):
        self.open()
        self.page.locator('#telegram-account-start').click()
        cancel=self.page.locator('#telegram-account-cancel')
        self.assertTrue(cancel.is_visible())
        self.assertTrue(cancel.is_enabled())
        cancel.click()
        self.page.wait_for_function("()=>document.getElementById('telegram-account-phase').textContent==='Не подключён'")
        self.assertEqual(self.writes,[('telegram','start'),('telegram','cancel')])
        for r in self.pending:
            r.fulfill(json={'phase':'connected','message':'TESTONLY late start response','outbound_allowed':False})
        self.page.wait_for_timeout(100)
        self.assertEqual(self.page.locator('#telegram-account-phase').inner_text(),'Не подключён')
        self.assertNotIn('late start',self.page.locator('#telegram-account-message').inner_text())
        self.assertEqual(self.errors,[])

    def test_persisted_pageshow_refreshes_status_and_restarts_polling(self):
        self.open()
        self.page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
        self.states['telegram']='connected'
        self.page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        self.page.wait_for_function("()=>document.getElementById('telegram-account-phase').textContent==='Подключён'",timeout=1500)
        self.states['telegram']='expired'
        self.page.wait_for_function("()=>document.getElementById('telegram-account-phase').textContent==='Время входа истекло'",timeout=3500)
        self.assertEqual(self.writes,[])
        self.assertEqual(self.errors,[])

    def test_pending_action_has_a_bounded_timeout(self):
        self.page.add_init_script("const realTimeout=window.setTimeout.bind(window);window.setTimeout=(fn,ms,...args)=>realTimeout(fn,ms>=10000?150:ms,...args)")
        self.open()
        self.page.locator('#telegram-account-start').click()
        self.page.wait_for_function("()=>document.getElementById('telegram-account-message').textContent.includes('Время ожидания')",timeout=1500)
        self.assertTrue(self.page.locator('#telegram-account-cancel').is_enabled())
        self.assertEqual(self.writes,[('telegram','start')])
        self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
