# Копия отправленного письма в папку «Отправленные» почтового ящика (IMAP APPEND).
# SMTP сам не сохраняет письмо — это делает клиент. Копия — best effort: ошибка IMAP
# не отменяет уже состоявшуюся доставку и не должна ронять отправку.
import imaplib
import unittest
from email.message import EmailMessage
from email.utils import make_msgid
from unittest.mock import patch

from own_test_tg_email import TelegramEmailTestAdapters

CHECKED=dict(email='repustar@yandex.com',password='SECRET',imap_host='imap.example.org',
             imap_port=993,smtp_host='smtp.example.org',smtp_port=465)


def make_message():
    message=EmailMessage()
    message['From']='repustar@yandex.com'
    message['To']='repustar@yandex.com'
    message['Subject']='TESTONLY subject'
    message['Message-ID']=make_msgid(domain='yandex.com')
    message.set_content('TESTONLY body')
    return message


def make_adapter():
    return TelegramEmailTestAdapters(registry=None,allowed_endpoints={'email':'repustar@yandex.com'})


class FakeIMAP:
    """Минимальный IMAP: LIST отдаёт mail.ru-стиль с \\Sent и UTF-7 именем."""
    calls=[]

    def __init__(self,boxes=None,fail=False):
        self._boxes=boxes if boxes is not None else [b'(\\HasNoChildren \\Sent) "/" "&BB4EQgQ4BDQENw=="']
        self._fail=fail
        FakeIMAP.calls.append('connect')

    def login(self,email,password):
        FakeIMAP.calls.append(('login',email))
        if self._fail: raise AssertionError('login failed')

    def list(self):
        return 'OK',self._boxes

    def select(self,mailbox,readonly=False):
        FakeIMAP.calls.append(('select',mailbox))
        return 'OK',[b'1']

    def append(self,mailbox,flags,date_time,message):
        FakeIMAP.calls.append(('append',mailbox,flags,message))

    def logout(self):
        FakeIMAP.calls.append('logout')


class SentCopyTests(unittest.TestCase):
    def setUp(self):
        FakeIMAP.calls=[]

    def test_appends_to_sent_folder_flagged_seen(self):
        adapter=make_adapter()
        message=make_message()
        fake=FakeIMAP()
        with patch('imaplib.IMAP4_SSL',lambda *a,**kw:fake):
            adapter._copy_to_sent(CHECKED,message)
        appends=[c for c in FakeIMAP.calls if c[0]=='append']
        self.assertEqual(len(appends),1)
        mailbox,flags,message_bytes=appends[0][1],appends[0][2],appends[0][3]
        self.assertEqual(mailbox,b'&BB4EQgQ4BDQENw==')  # «Отправленные» mail.ru в UTF-7
        self.assertEqual(flags,'\\Seen')
        self.assertIn(b'TESTONLY subject',message_bytes)
        self.assertIn(b'TESTONLY body',message_bytes)
        self.assertIn('logout',[c if isinstance(c,str) else c[0] for c in FakeIMAP.calls])

    def test_fallback_folder_without_sent_flag(self):
        adapter=make_adapter()
        boxes=[b'(\\HasNoChildren) "/" "INBOX"']
        with patch('imaplib.IMAP4_SSL',lambda *a,**kw:FakeIMAP(boxes=boxes)):
            adapter._copy_to_sent(CHECKED,make_message())
        appends=[c for c in FakeIMAP.calls if c[0]=='append']
        self.assertEqual(len(appends),1)
        self.assertEqual(appends[0][1],b'Sent')

    def test_imap_failure_never_raises(self):
        adapter=make_adapter()
        with patch('imaplib.IMAP4_SSL',lambda *a,**kw:FakeIMAP(fail=True)):
            adapter._copy_to_sent(CHECKED,make_message())  # тишина: доставка уже состоялась
        self.assertTrue(any(c=='connect' if isinstance(c,str) else c[0]=='connect' for c in FakeIMAP.calls))


if __name__=='__main__':
    unittest.main()
