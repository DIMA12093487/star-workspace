"""TESTONLY intercepted WhatsApp UI regression; no external login."""
import unittest
from test_account_workspace_browser import AccountWorkspace

class WhatsAppInline(unittest.TestCase):
    setUp=AccountWorkspace.setUp
    tearDown=AccountWorkspace.tearDown
    open=AccountWorkspace.open
    posts=AccountWorkspace.posts

    def test_inline_qr_instructions_and_provider_failure_are_visible(self):
        self.accounts=[{'id':'one','provider':'whatsapp','phase':'qr_ready','message':'Сканируйте QR-код своим WhatsApp','qr_revision':1}]
        self.page.add_init_script('window.popupCalls=0;window.open=()=>{popupCalls++;throw new Error("Popup forbidden")}')
        self.open('whatsapp')
        self.page.get_by_text('Откройте WhatsApp на телефоне → Связанные устройства → Привязать устройство.',exact=True).wait_for()
        qr=self.page.locator('.aw-card img.aw-qr');qr.wait_for()
        self.page.wait_for_function('()=>document.querySelector("img.aw-qr")?.naturalWidth>0')
        self.assertEqual(self.page.evaluate('window.popupCalls'),0)
        self.accounts[0].update(phase='error',message='Отдельный профиль WhatsApp уже занят.')
        self.page.get_by_text('Отдельный профиль WhatsApp уже занят.',exact=True).wait_for(timeout=5000)
        self.assertEqual(qr.count(),0)
        self.assertEqual(self.posts(),[])
        self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
