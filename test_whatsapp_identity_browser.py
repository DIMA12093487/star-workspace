"""TESTONLY full WhatsApp identity; no real accounts/network/auth."""
import unittest
import test_account_workspace_browser as harness
class WhatsAppIdentity(unittest.TestCase):
    setUp=harness.AccountWorkspace.setUp
    tearDown=harness.AccountWorkspace.tearDown
    open=harness.AccountWorkspace.open
    posts=harness.AccountWorkspace.posts
    def test_connected_name_and_full_number_are_visible_and_safe(self):
        self.accounts=[{'id':'one','provider':'whatsapp','phase':'connected','name':'TESTONLY Owner','phone':'+1 202 555 0199','profile_observed':True,'outbound_allowed':False}]
        self.open('whatsapp')
        self.assertEqual(self.page.locator('.aw-title h2').inner_text(),'TESTONLY Owner')
        self.assertEqual(self.page.get_by_text('+1 202 555 0199',exact=True).count(),1)
        self.assertEqual(self.posts(),[])
        self.assertEqual(self.errors,[])
    def test_custom_label_does_not_hide_owner_name(self):
        self.accounts=[{'id':'one','provider':'whatsapp','phase':'connected','label':'TESTONLY Sales','name':'TESTONLY Owner','phone':'+1 202 555 0199','profile_observed':True}]
        self.open('whatsapp')
        self.assertEqual(self.page.locator('.aw-title h2').inner_text(),'TESTONLY Sales')
        self.assertEqual(self.page.locator('.aw-profile-name').inner_text(),'TESTONLY Owner')
        self.assertEqual(self.page.get_by_text('+1 202 555 0199',exact=True).count(),1)
    def test_all_identity_fields_and_real_png_are_visible_on_narrow_screens(self):
        import io
        from PIL import Image
        out=io.BytesIO();Image.new('RGB',(40,40),'blue').save(out,format='PNG')
        self.page.route('**/avatar',lambda r:r.fulfill(content_type='image/png',body=out.getvalue()))
        self.accounts=[{'id':'one','provider':'whatsapp','phase':'connected','label':'TESTONLY Sales','name':'TESTONLY Owner','phone':'+1 202 555 0199','username':'testonly_owner','profile_observed':True,'avatar_kind':'provider_photo','avatar_available':True,'avatar_revision':'testonly-1','avatar_url':'/api/account-connections/whatsapp/accounts/one/avatar'}]
        self.open('whatsapp')
        self.page.wait_for_function('()=>document.querySelector("img.aw-avatar")?.naturalWidth>0')
        for width in (1440,390,320):
            self.page.set_viewport_size({'width':width,'height':850})
            self.assertEqual(self.page.locator('.aw-profile-name').inner_text(),'TESTONLY Owner')
            self.assertEqual(self.page.locator('.aw-phone').inner_text(),'+1 202 555 0199')
            self.assertEqual(self.page.locator('.aw-username').inner_text(),'@testonly_owner')
            self.assertTrue(self.page.locator('img.aw-avatar').evaluate('e=>e.complete&&e.naturalWidth===40'))
            self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'),width)
        self.assertEqual(self.posts(),[])
        self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
