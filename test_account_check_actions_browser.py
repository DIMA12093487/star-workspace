"""Account actions in a request-isolated browser; no OAuth network."""
import unittest
from pathlib import Path
import newtest_account_unified_browser as fixture

class AccountCheckActions(unittest.TestCase):
    def setUp(self):
        fixture.STAGE=Path(__file__).resolve().parent/'web'
        fixture.UnifiedAccounts.setUp(self)
        self.accounts=[dict(id='one',phase='connected',method='oauth',configured=True,
                            email='fixture@gmail.com',oauth_providers=[dict(id='google',name='Google / Gmail',available=True)])]
    tearDown=fixture.UnifiedAccounts.tearDown
    open=fixture.UnifiedAccounts.open
    def test_google_check_reopens_official_identity_flow(self):
        self.open('email');p=self.page
        p.evaluate("window.open=()=>({closed:false,close(){this.closed=true},location:{replace(u){window.checkedGoogleURL=u}}})")
        def start(route):
            self.posts.append((route.request.url,route.request.post_data_json))
            route.fulfill(json=dict(phase='waiting',method='oauth',authorization_url='https://accounts.google.com/o/oauth2/v2/auth?state=fixture'))
        p.route('**/api/account-connections/email/accounts/one/start',start)
        p.get_by_role('button',name='Проверить подключение',exact=True).click()
        p.wait_for_function('()=>!!window.checkedGoogleURL')
        self.assertEqual(self.posts[-1][1],dict(provider='google'))
        self.assertTrue(p.evaluate('checkedGoogleURL').startswith('https://accounts.google.com/'))
        self.assertEqual(self.errors,[])
    def test_delete_red_and_right_aligned_desktop_mobile(self):
        self.open('email');p=self.page
        p.route('**/live-theme.css',lambda r:r.fulfill(content_type='text/css',body=(Path(__file__).resolve().parent/'web/leads-workspace.css').read_bytes()))
        p.evaluate("()=>new Promise(resolve=>{const link=document.createElement('link');link.rel='stylesheet';link.href='/live-theme.css';link.onload=resolve;document.head.append(link)})")
        for width in (1440,390,320):
            p.set_viewport_size(dict(width=width,height=960))
            state=p.locator('.aw-delete').evaluate('e=>{let s=getComputedStyle(e),r=e.getBoundingClientRect(),a=e.parentElement.getBoundingClientRect();return {color:s.color,bg:s.backgroundColor,right:r.right,parentRight:a.right}}')
            self.assertEqual(state['bg'],'rgba(0, 0, 0, 0)')
            self.assertEqual(state['color'],'rgb(255, 157, 157)')
            p.locator('.aw-delete').hover()
            p.wait_for_timeout(200)
            self.assertEqual(p.locator('.aw-delete').evaluate('e=>getComputedStyle(e).backgroundColor'),'rgb(140, 38, 63)')
            p.mouse.move(0,0)
            p.wait_for_timeout(200)
            self.assertAlmostEqual(state['right'],state['parentRight'],delta=1)
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        self.assertEqual(self.posts,[])
        self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
