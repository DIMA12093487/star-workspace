"""Offline modern WhatsApp DOM fixtures. No profile, network or live sends."""
import unittest
from html import escape
from playwright.sync_api import sync_playwright
from own_test_whatsapp import WhatsAppTestAdapter

HEX = '3EB03B9DF57D051B58EC6D'
ENDPOINT = 'https://wa.me/79535540146'
TEXT = 'TESTONLY modern receipt'


def modern(ident=HEX, sender='Вы:', ack=' Доставлено ', text=TEXT):
    return (f'<div role="row"><div data-id="{escape(ident)}" data-testid="conv-msg-{escape(ident)}">'
            '<div data-testid="msg-container"><div><div>'
            f'<span aria-label="{escape(sender)}">{escape(sender)}</span></div></div>'
            f'<span class="selectable-text">{escape(text)}</span>'
            f'<div data-testid="msg-meta"><span aria-label="{escape(ack)}"><svg width="12" height="12"></svg></span></div>'
            '</div></div></div>')


class ModernReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='chrome', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.context = self.browser.new_context(service_workers='block')
        self.addCleanup(self.context.close)
        self.requests = []
        def deny(route):
            self.requests.append(route.request.url)
            route.abort()
        self.context.route('**/*', deny)
        self.page = self.context.new_page()
        self.adapter = WhatsAppTestAdapter(None, ENDPOINT)

    def fixture(self, rows):
        self.page.set_content('<div id="main"><header><span data-testid="conversation-info-header-chat-title">'
                              '+7 953 554 01 46</span></header>' + rows + '</div>')

    def tearDown(self):
        self.assertEqual(self.requests, [])

    def test_raw_hex_outgoing_rows_are_found_without_legacy_class(self):
        for ident, sender in ((HEX, 'Вы:'), (HEX.lower(), 'You:')):
            with self.subTest(ident=ident):
                self.fixture(modern(ident=ident, sender=sender))
                self.adapter._target(self.page)
                self.assertEqual(set(self.adapter._rows(self.page)), {ident})
                self.assertEqual(self.page.locator('.message-out').count(), 0)


    def test_acknowledgement_exact_localized_labels_and_pending_refusal(self):
        for label in (' Доставлено ', 'Отправлено', 'Прочитано', ' Sent ', 'Delivered', 'Read'):
            self.fixture(modern(ack=label))
            self.assertTrue(self.adapter._acknowledged(self.page.locator('[data-id]')))
        for label in ('Sending', 'Pending', 'Не отправлено', 'Delivered unknown'):
            self.fixture(modern(ack=label))
            self.assertFalse(self.adapter._acknowledged(self.page.locator('[data-id]')))
        self.fixture(modern().replace('</svg></span>', '</svg></span><span aria-label="Read"><svg width="12" height="12"></svg></span>'))
        self.assertFalse(self.adapter._acknowledged(self.page.locator('[data-id]')))

    def test_empty_accessibility_sender_marker_is_valid_but_quotes_are_not(self):
        self.fixture(modern().replace('aria-label="Вы:">Вы:</span>', 'aria-label="Вы:"></span>'))
        self.assertEqual(set(self.adapter._rows(self.page)), {HEX})
        self.fixture(modern(sender='Someone:').replace('TESTONLY modern receipt', '<span aria-label="Вы:">Quote</span>'))
        self.assertEqual(self.adapter._rows(self.page), {})

    def test_malformed_mismatched_and_duplicate_ids_refused(self):
        for html in (modern(ident='bad'), modern().replace('conv-msg-'+HEX, 'conv-msg-'+'F'*22), modern()+modern()):
            self.fixture(html)
            with self.assertRaises(RuntimeError): self.adapter._rows(self.page)
        self.fixture(modern(sender='Someone:'))
        self.assertEqual(self.adapter._rows(self.page), {})

    def send_fixture(self, existing='', inserted=None):
        import json
        if inserted is None: inserted=modern()
        self.fixture(existing+'<footer><div role="textbox" contenteditable="true"></div><button aria-label="Send">Send</button></footer>')
        self.page.evaluate('html=>{window.clicks=0;document.querySelector("button").onclick=()=>{window.clicks++;document.querySelector("footer").insertAdjacentHTML("beforebegin",html);document.querySelector("[role=textbox]").innerText=""}}',inserted)
        self.adapter._owner=lambda page:'12025550199'

    def test_modern_send_accepts_exact_new_receipt_once(self):
        import threading
        self.send_fixture(existing=modern(ident='A'*22,text='OLD TESTONLY'))
        self.assertEqual(self.adapter._send_page(self.page,'12025550199',TEXT,threading.Event()),{'status':'accepted','provider_message_id':HEX})
        self.assertEqual(self.page.evaluate('window.clicks'),1)

    def test_existing_same_text_not_reused_and_multiple_new_refused(self):
        import threading
        for existing,inserted in ((modern(),''),('',modern()+modern(ident='B'*22))):
            self.send_fixture(existing,inserted)
            with self.assertRaises(RuntimeError):self.adapter._send_page(self.page,'12025550199',TEXT,threading.Event())
            self.assertEqual(self.page.evaluate('window.clicks'),1)

if __name__ == '__main__':
    unittest.main()
