"""Modern WhatsApp own-profile DOM only. TESTONLY, no network/account access."""
import io,unittest
from PIL import Image
from playwright.sync_api import sync_playwright
from account_whatsapp import WhatsAppConnector
import base64

class ModernProfile(unittest.TestCase):
    def test_unavailable_username_and_untrusted_drawer_are_not_identity(self):
        from account_whatsapp_profile import collect
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page();page.route('**/*',lambda r:r.abort())
                page.set_content('<div data-testid="profile-drawer"><header data-testid="profile-drawer-header"><span>Профиль</span></header><div><span>Номер телефона</span><span>+1 202 555 0199</span></div><div><span>Имя пользователя</span><span>Скоро появится</span></div><div data-testid="profile-pic-picker"><img></div></div><div><span>Username</span><span>FORBIDDEN_CHAT_OWNER</span></div>')
                panel=page.locator('[data-testid="profile-drawer"]')
                data,png=collect(panel,lambda:1000)
                self.assertEqual(data,{'phone':'+1 202 555 0199','profile_observed':True})
                self.assertIsNone(png)
                page.locator('[data-testid="profile-drawer-header"]').evaluate('e=>e.remove()')
                self.assertIsNone(collect(panel,lambda:1000))
            finally:browser.close()

    def test_minimized_safe_profile_collects_business_identity_and_photo(self):
        out=io.BytesIO();Image.new('RGB',(40,40),'blue').save(out,format='PNG')
        image='data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()
        html='''<div id="app"><button aria-label="Профиль" onclick="document.querySelector('[data-testid=profile-drawer]').hidden=false">Profile</button><div data-testid="profile-drawer" hidden><header data-testid="profile-drawer-header"><span>Профиль</span></header><div><div><div><div data-testid="profile-pic-picker"><img src="IMAGE"></div></div><div><div><div>TESTONLY Business</div><div></div><div></div></div></div></div><div data-testid="profile-business-information">Информация о компании</div><div role="group"><div>icon</div><div><span>Номер телефона</span><span>+1 202 555 0199</span></div></div><div role="group"><div>icon</div><div><span>Имя пользователя</span><span>testonly_owner</span></div></div></div></div><div id="chats">FORBIDDEN CHAT CONTENT</div></div>'''.replace('IMAGE',image)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page();page.route('**/*',lambda r:r.abort())
                page.set_content(html)
                data,png=WhatsAppConnector()._read_self_profile(page)
                self.assertEqual(data,dict(profile_observed=True,name='TESTONLY Business',phone='+1 202 555 0199',username='testonly_owner'))
                self.assertTrue(png and png.startswith(b'\x89PNG'))
                self.assertNotIn('FORBIDDEN',repr(data))
            finally:browser.close()
