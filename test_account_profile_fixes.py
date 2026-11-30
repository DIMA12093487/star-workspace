"""TESTONLY auth-only provider seams: avatars, rotating QR and safe archive wait."""
import base64
import io
import threading
import unittest
from unittest.mock import Mock
from PIL import Image

class ProfileFixes(unittest.TestCase):
    def test_telegram_generates_decodable_initials_avatar_for_verified_owner_without_photo(self):
        from account_telegram import AccountTelegram
        proc=Mock();proc.poll.return_value=None
        backend=AccountTelegram(popen=lambda *a,**kw:proc,background=False)
        backend.start()
        backend._accept(dict(phase='connected',verified=True,reopened=True,user_id=42,name='Анна Смирнова',phone='123456789'))
        image=backend.avatar()
        self.assertIsInstance(image,bytes)
        with Image.open(io.BytesIO(image)) as png:
            self.assertEqual(png.format,'PNG');self.assertEqual(png.size,(256,256))
            self.assertGreater(len(png.getcolors(maxcolors=1000000)),1)
        backend.cancel();self.assertIsNone(backend.avatar())

    def test_whatsapp_rotating_qr_has_monotonic_public_revision_not_token(self):
        from account_whatsapp import WhatsAppConnector
        backend=WhatsAppConnector()
        backend._publish('qr_ready','TESTONLY',b'TESTONLY PNG 1')
        first=backend.status()['qr_revision']
        backend._publish('qr_ready','TESTONLY',b'TESTONLY PNG 1')
        self.assertEqual(backend.status()['qr_revision'],first)
        backend._publish('qr_ready','TESTONLY',b'TESTONLY PNG 2')
        self.assertGreater(backend.status()['qr_revision'],first)
        self.assertNotIn('TESTONLY PNG',str(backend.status()))

    def test_whatsapp_wait_closed_refuses_profile_archive_while_owner_alive(self):
        from account_whatsapp import WhatsAppConnector
        backend=WhatsAppConnector();gate=threading.Event()
        backend._thread=threading.Thread(target=lambda:gate.wait(2));backend._thread.start()
        try:self.assertFalse(backend.wait_closed(.01))
        finally:gate.set();backend._thread.join(2)
        self.assertTrue(backend.wait_closed(.01))

if __name__=='__main__':unittest.main()
