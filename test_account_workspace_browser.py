"""TESTONLY isolated account workspace. Every HTTP request intercepted; no login/network."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent

class AccountWorkspace(unittest.TestCase):
    def setUp(self):
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(channel='chrome', headless=True)
        self.page = self.browser.new_page(viewport={'width': 1100, 'height': 850})
        self.page.set_default_timeout(2000)
        self.accounts = [{'id':'one','provider':'telegram','phase':'disconnected','outbound_allowed':False}]
        self.requests=[]; self.errors=[]; self.pending=[]; self.hold=None
        self.page.on('pageerror', lambda e:self.errors.append(str(e)))
        def route(r):
            path=urlsplit(r.request.url).path
            if path=='/':
                return r.fulfill(content_type='text/html',body='<html><head><meta charset="utf-8"><link rel="stylesheet" href="/account-workspace.css"></head><body><aside id="untouched">shared sidebar</aside><section id="account-connections"></section><script src="/account-workspace.js"></script></body></html>')
            if path in ['/account-workspace.js','/account-workspace.css']:
                f=ROOT/'web'/path[1:]
                return r.fulfill(content_type='text/javascript' if path.endswith('.js') else 'text/css',body=f.read_bytes() if f.exists() else b'')
            if path.startswith('/api/account-connections/'):
                self.requests.append({'path':path,'method':r.request.method,'headers':r.request.headers,'body':r.request.post_data_json if r.request.method=='POST' else None})
                if path.endswith('/accounts'):
                    if r.request.method=='POST':
                        self.accounts.append({'id':'two','phase':'disconnected'})
                        return r.fulfill(json=self.accounts[-1])
                    return r.fulfill(json={'accounts':self.accounts})
                a=next((a for a in self.accounts if a['id']==path.split('/')[-2]),self.accounts[0])
                action=path.split('/')[-1]
                if action==self.hold:self.pending.append(r);return
                if action=='start':a['phase']='qr_ready'
                if action=='cancel':a['phase']='disconnected'
                if action=='password':a['phase']='connected'
                if action in ['qr.png','avatar']:return r.fulfill(content_type='image/png',body=__import__('base64').b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aU1sAAAAASUVORK5CYII='))
                return r.fulfill(json=dict(a))
            self.errors.append('unexpected network '+r.request.url);return r.abort()
        self.page.route('**/*',route)
    def tearDown(self):
        for r in self.pending:
            try:r.abort()
            except Exception:pass
        self.browser.close();self.pw.stop()
    def open(self,provider='telegram'):
        self.page.goto('http://testonly.invalid/')
        self.assertTrue(self.page.evaluate("typeof window.StarAccountWorkspace?.mount==='function'"), 'mount hook missing')
        self.page.evaluate('(provider)=>window.workspace=StarAccountWorkspace.mount(document,{provider})',provider)
        self.page.locator('[data-account-id="one"]').wait_for()
    def posts(self):return [r for r in self.requests if r['method']=='POST']
    def test_list_and_add_do_not_start_login(self):
        self.open();self.assertEqual(self.posts(),[])
        self.page.get_by_role('button',name='добавить аккаунт').click()
        self.page.locator('[data-account-id="two"]').wait_for()
        self.assertEqual([r['path'].split('/')[-1] for r in self.posts()],['accounts'])
        self.assertEqual(self.page.locator('#untouched').inner_text(),'shared sidebar')
        self.assertEqual(self.errors,[])

    def test_explicit_start_qr_and_cancel_late_response(self):
        self.hold='start';self.open()
        self.page.get_by_role('button',name='подключить',exact=True).click()
        self.page.get_by_role('button',name='отменить',exact=True).click()
        self.page.get_by_text('не подключён',exact=True).wait_for()
        for r in self.pending:r.fulfill(json={'id':'one','phase':'connected'})
        self.pending=[];self.page.wait_for_timeout(80)
        self.assertEqual(self.page.get_by_text('подключён',exact=True).count(),0)
        self.assertEqual([r['path'].split('/')[-1] for r in self.posts()],['start','cancel'])
        self.hold=None
        self.page.get_by_role('button',name='подключить',exact=True).click()
        self.page.locator('img.aw-qr').wait_for()
        qr=[r for r in self.requests if r['path'].endswith('qr.png')]
        self.assertTrue(qr)
        for r in self.requests:self.assertEqual(r['headers'].get('x-repustar-request'),'1')
        self.assertEqual(self.errors,[])

    def test_local_two_factor_masked_cleared_and_cancelled_form_cannot_submit(self):
        self.accounts[0]['phase']='password_required';self.open()
        password=self.page.get_by_label('облачный пароль')
        self.assertEqual(password.get_attribute('type'),'password')
        password.fill('TESTONLY_NOT_A_SECRET')
        self.page.get_by_role('button',name='подтвердить',exact=True).click()
        self.page.get_by_text('подключён',exact=True).wait_for()
        self.assertEqual(self.posts()[-1]['body'],{'password':'TESTONLY_NOT_A_SECRET'})
        self.assertEqual(self.page.locator('input[type=password]').count(),0)
        self.assertEqual(self.page.evaluate('localStorage.length'),0)
        self.page.evaluate("workspace.destroy()")
        self.accounts[0]['phase']='password_required'
        self.page.evaluate("window.workspace=StarAccountWorkspace.mount(document,{provider:'telegram'})")
        password.wait_for();password.fill('TESTONLY_CANCELLED')
        self.page.evaluate("window.staleForm=document.querySelector('form')")
        self.page.get_by_role('button',name='отменить',exact=True).click()
        self.page.get_by_text('не подключён',exact=True).wait_for()
        self.page.evaluate("staleForm.dispatchEvent(new Event('submit',{cancelable:true}))")
        self.page.wait_for_timeout(100)
        self.assertEqual([r['path'].split('/')[-1] for r in self.posts()],['password','cancel'])

    def test_email_official_popup_no_password_or_fake_connection(self):
        self.accounts[0]['oauth_providers']=[{'id':'google','name':'Google / Gmail','available':True},{'id':'yandex','name':'Яндекс Почта','available':False,'reason':'Нужно OAuth-приложение'}]
        self.page.add_init_script("window.open=()=>({closed:false,location:{replace:u=>window.popupTarget=u},close(){this.closed=true}})")
        self.open('email');self.assertEqual(self.posts(),[])
        self.assertEqual(self.page.locator('input').count(),0)
        self.page.locator('.aw-service-select').select_option('yandex')
        self.assertTrue(self.page.get_by_role('button',name='Войти через Яндекс Почта').is_disabled())
        self.page.locator('.aw-service-select').select_option('google')
        self.accounts[0].update(phase='waiting',authorization_url='https://accounts.google.com/o/oauth2/auth?fixture=1')
        self.page.get_by_role('button',name='Войти через Google / Gmail').click()
        self.page.wait_for_function("window.popupTarget?.startsWith('https://accounts.google.com/')")
        self.assertEqual(self.posts()[-1]['body'],{'provider':'google'})
        self.assertEqual(self.page.get_by_text('подключён',exact=True).count(),0)
        self.assertEqual(self.page.locator('input[type=password]').count(),0)
        self.assertEqual(self.errors,[])

    def test_bfcache_refresh_and_single_polling_loop(self):
        self.open()
        self.page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
        before=len(self.requests);self.page.wait_for_timeout(2200);self.assertEqual(len(self.requests),before)
        self.accounts[0]['phase']='connected'
        self.page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        self.page.get_by_text('подключён',exact=True).wait_for()
        self.accounts[0]['phase']='expired'
        self.page.get_by_text('время входа истекло',exact=True).wait_for(timeout=4000)
        self.assertTrue(any(r['path'].endswith('/status') for r in self.requests))
        self.assertEqual(self.posts(),[]);self.assertEqual(self.errors,[])

    def test_timeout_retains_cancel_and_does_not_claim_stopped(self):
        self.page.add_init_script("const original=setTimeout.bind(window);window.setTimeout=(f,ms,...a)=>original(f,ms===15000?120:ms,...a)")
        self.hold='start';self.open()
        self.page.get_by_role('button',name='подключить',exact=True).click()
        self.page.get_by_text('время ожидания истекло',exact=True).wait_for()
        self.assertTrue(self.page.get_by_role('button',name='отменить',exact=True).is_enabled())
        self.hold='cancel';self.page.get_by_role('button',name='отменить',exact=True).click()
        self.page.get_by_text('время ожидания истекло',exact=True).wait_for()
        self.assertEqual(self.page.get_by_text('не подключён',exact=True).count(),0)
        self.assertTrue(self.page.get_by_role('button',name='отменить',exact=True).is_enabled())
        self.assertEqual(self.errors,[])

    def test_pagehide_clears_secret_and_ignores_late_action(self):
        self.accounts[0]['phase']='password_required';self.hold='password';self.open()
        self.page.get_by_label('облачный пароль').fill('TESTONLY')
        self.page.get_by_role('button',name='подтвердить',exact=True).click()
        self.page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
        for r in self.pending:r.fulfill(json={'id':'one','phase':'connected'})
        self.pending=[];self.page.wait_for_timeout(80)
        self.assertEqual(self.page.get_by_text('подключён',exact=True).count(),0)
        self.assertEqual(self.page.locator('input[type=password]').evaluate_all("es=>es.every(e=>e.value==='')"),True)
        self.page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        self.page.get_by_label('облачный пароль').wait_for()
        self.assertTrue(self.page.get_by_role('button',name='подтвердить',exact=True).is_enabled())

    def test_provider_identity_safe_avatars_and_mobile_glass_cards(self):
        self.accounts=[{'id':'one','phase':'connected','name':'<img src=x onerror=alert(1)>','phone':'+70000000000','username':'@testonly','avatar_url':'https://outside.invalid/avatar'}, {'id':'two','phase':'connected','name':'тестовый аккаунт','avatar_url':'/api/account-connections/whatsapp/accounts/two/avatar'}]
        self.open('whatsapp')
        self.assertEqual(self.page.locator('[data-account-id=one] h2').inner_text(),'<img src=x onerror=alert(1)>')
        self.assertEqual(self.page.locator('[data-account-id=one] img').count(),0)
        self.assertEqual(self.page.get_by_text('+70000000000',exact=True).count(),1)
        self.assertEqual(self.page.get_by_text('@testonly',exact=True).count(),1)
        self.page.wait_for_timeout(60)
        self.assertTrue(any(r['path'].endswith('/two/avatar') for r in self.requests))
        self.assertNotEqual(self.page.locator('.aw-card').first.evaluate('e=>getComputedStyle(e).backdropFilter'),'none')
        self.page.set_viewport_size({'width':320,'height':900})
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        self.assertTrue(all('/whatsapp/' in r['path'] for r in self.requests))
        self.assertEqual(self.posts(),[]);self.assertEqual(self.errors,[])

    def test_late_status_cannot_reverse_cancel(self):
        self.hold='status';self.accounts[0]['phase']='password_required';self.open()
        self.page.wait_for_timeout(60)
        self.page.get_by_role('button',name='отменить',exact=True).click()
        self.page.get_by_text('не подключён',exact=True).wait_for()
        for r in self.pending:r.fulfill(json={'phase':'password_required'})
        self.pending=[];self.page.wait_for_timeout(60)
        self.assertEqual(self.page.locator('input[type=password]').count(),0)
        self.assertEqual(self.page.get_by_text('не подключён',exact=True).count(),1)

    def test_request_policy_remount_and_detached_controls_are_inert(self):
        self.page.add_init_script("window.fetchOptions=[];const nativeFetch=fetch.bind(window);window.fetch=(url,o)=>{fetchOptions.push({url,cache:o.cache,credentials:o.credentials,mode:o.mode,redirect:o.redirect,signal:!!o.signal});return nativeFetch(url,o)};window.activeIntervals=new Set();const si=setInterval.bind(window),ci=clearInterval.bind(window);window.setInterval=(...a)=>{const i=si(...a);activeIntervals.add(i);return i};window.clearInterval=i=>{activeIntervals.delete(i);ci(i)}")
        self.open()
        self.page.evaluate("window.oldStart=document.querySelector('.aw-actions button');window.oldAdd=document.querySelector('.aw-primary');window.workspace=StarAccountWorkspace.mount(document,{provider:'whatsapp'});oldStart.click();oldAdd.click()")
        self.page.locator('[data-account-id=one]').wait_for()
        self.assertEqual(self.page.evaluate('activeIntervals.size'),1)
        self.assertEqual(self.posts(),[])
        for o in self.page.evaluate('fetchOptions'):
            self.assertEqual(o['cache'],'no-store');self.assertEqual(o['credentials'],'same-origin')
            self.assertEqual(o.get('mode'),'same-origin');self.assertEqual(o.get('redirect'),'error');self.assertTrue(o['signal'])
        self.page.evaluate('workspace.destroy()')
        self.assertEqual(self.page.evaluate('activeIntervals.size'),0)
        self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
