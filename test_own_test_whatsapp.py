"""TESTONLY: offline fixtures; no account/profile/network access."""
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ENDPOINT = 'https://wa.me/79535540146'
IDENT = 'a' * 32


class Registry:
    def __init__(self, root):
        from account_whatsapp import WhatsAppConnector
        self._lock = threading.RLock()
        self.calls = 0
        self.removed = False
        self.svc = WhatsAppConnector(profile=Path(root) / 'TESTONLY')
        self.svc._phase = 'connected'
        self.cache = SimpleNamespace(record={'phone': '+1 202 555 0199', 'last_observed': 1})

    def service(self, channel, account_id):
        self.calls += 1
        if self.removed:
            raise KeyError(account_id)
        return self.svc

    def _cache(self, channel, account_id):
        return self.cache


class Guards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='TESTONLY-wa-')
        self.addCleanup(self.tmp.cleanup)
        self.registry = Registry(self.tmp.name)

    def adapter(self):
        from own_test_whatsapp import WhatsAppTestAdapter
        return WhatsAppTestAdapter(self.registry, ENDPOINT)

    def test_restart_saved_receipt_is_passive_preflight_not_fresh_identity(self):
        adapter = self.adapter()
        self.registry.svc._phase = 'disconnected'
        with patch('account_whatsapp_native.native_context', side_effect=AssertionError('launch')):
            result = adapter.available('whatsapp', IDENT)
        self.assertTrue(result['ready'])
        self.assertIn('fresh identity required', result['reason'])
        self.assertEqual(self.registry.svc._phase, 'disconnected')
        self.assertFalse((Path(self.tmp.name) / 'TESTONLY').exists())

    def test_saved_receipt_never_overrides_error_busy_or_stop(self):
        adapter = self.adapter()
        for phase in ('error', 'expired', 'starting', 'qr_ready', 'unknown'):
            self.registry.svc._phase = phase
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])
        for phase in ('connected', 'disconnected'):
            self.registry.svc._phase = phase
            self.registry.svc._stop.set()
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])
            self.registry.svc._stop.clear()
            self.registry.svc._thread = SimpleNamespace(is_alive=lambda: True)
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])
            self.registry.svc._thread = None
        self.registry.svc._phase = 'disconnected'
        for receipt in ({}, {'last_observed': 1}, {'phone': '+1 202 555 0199'},
                        {'last_observed': 1, 'phone': 'TESTONLY invalid'}):
            self.registry.cache.record = receipt
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])

    def test_profile_busy_refuses_before_native(self):
        from account_whatsapp import _profile_guard
        adapter = self.adapter()
        with _profile_guard(self.registry.svc._profile):
            with patch('account_whatsapp_native.native_context', side_effect=AssertionError('launch')):
                with self.assertRaises(RuntimeError):
                    adapter.send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')

    def test_service_busy_refuses_before_native(self):
        held = threading.Event()
        release = threading.Event()
        def owner():
            with self.registry.svc._lock:
                held.set()
                release.wait(5)
        thread = threading.Thread(target=owner)
        thread.start()
        self.assertTrue(held.wait(2))
        try:
            adapter = self.adapter()
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])
            with patch('account_whatsapp_native.native_context', side_effect=AssertionError('launch')):
                with self.assertRaises(RuntimeError):
                    adapter.send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        finally:
            release.set()
            thread.join(3)

    def test_wrong_channel_and_endpoint_before_registry(self):
        adapter = self.adapter()
        for channel, endpoint in [('telegram', ENDPOINT), ('whatsapp', ENDPOINT + '/'),
                                  ('whatsapp', 'https://wa.me/+79535540146')]:
            with self.assertRaises(ValueError):
                adapter.send(channel, IDENT, endpoint, 'TESTONLY')
        self.assertEqual(self.registry.calls, 0)

    def test_constructor_rejects_nonliteral_digits(self):
        from own_test_whatsapp import WhatsAppTestAdapter
        for endpoint in ['https://wa.me/７９５３５５４０１４６', 'https://wa.me/079535540146',
                         'https://wa.me/79535540146?text=x', 'http://wa.me/79535540146']:
            with self.assertRaises(ValueError):
                WhatsAppTestAdapter(self.registry, endpoint)

    def test_available_is_passive_and_receipt_required(self):
        adapter = self.adapter()
        with patch('account_whatsapp_native.native_context', side_effect=AssertionError('launch')):
            self.assertTrue(adapter.available('whatsapp', IDENT)['ready'])
            self.registry.cache.record = {}
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])
            self.assertFalse(adapter.available('email', IDENT)['ready'])
        self.assertFalse((Path(self.tmp.name) / 'TESTONLY').exists())

    def test_busy_removed_auth_and_legacy_refused_before_native(self):
        from account_registry import DEFAULT_IDS
        adapter = self.adapter()
        with patch('account_whatsapp_native.native_context', side_effect=AssertionError('launch')):
            with self.assertRaises(RuntimeError):
                adapter.send('whatsapp', DEFAULT_IDS['whatsapp'], ENDPOINT, 'TESTONLY')
            self.registry.svc._thread = SimpleNamespace(is_alive=lambda: True)
            self.assertFalse(adapter.available('whatsapp', IDENT)['ready'])
            with self.assertRaises(RuntimeError):
                adapter.send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
            self.registry.svc._thread = None
            self.registry.removed = True
            with self.assertRaises(RuntimeError):
                adapter.send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')


class DOM(Guards):
    def setUp(self):
        super().setUp()
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.addCleanup(self.pw.stop)
        self.browser = self.pw.chromium.launch(channel='chrome', headless=True)
        self.addCleanup(self.browser.close)
        self.context = self.browser.new_context(service_workers='block')
        self.addCleanup(self.context.close)
        self.requests = []
        self.context.route('**/*', self.route)
        self.target = '+7 953 554 01 46'
        self.owner = '+1 202 555 0199'
        self.mode = 'ok'
        self.opens = 0
        self.closes = 0

    def route(self, route):
        self.requests.append(route.request.url)
        html = '''<div id="app"><button aria-label="Profile" onclick="document.querySelector('[data-testid=profile-drawer]').hidden=false">Profile</button>
        <section data-testid="profile-drawer" hidden><header data-testid="profile-drawer-header"><span>Profile</span></header>
        <div><span>Phone number</span><span>OWNER</span></div><button aria-label="Close" onclick="this.parentElement.hidden=true">Close</button></section>
        <div id="main"><header><span data-testid="conversation-info-header-chat-title" title="TARGET">TARGET</span></header>
        <div class="message-out" data-id="true_79535540146@c.us_OLD"><span class="selectable-text">TESTONLY</span><span data-icon="msg-check"></span></div>
        <footer><div contenteditable="true" role="textbox"></div><button data-testid="compose-btn-send" onclick="sendFixture()">Send</button></footer></div></div>
        <script>window.clicks=0;function sendFixture(){clicks++;if('MODE'==='none')return;
        const row=document.createElement('div');row.className='message-out';row.dataset.id='true_79535540146@c.us_NEW';
        const text=document.createElement('span');text.className='selectable-text';text.textContent=document.querySelector('#main footer [role=textbox]').innerText;
        row.append(text);if('MODE'!=='unknown'){const ack=document.createElement('span');ack.dataset.icon='msg-check';ack.textContent='✓';row.append(ack)}
        document.querySelector('#main footer').before(row);}</script>'''
        html = html.replace('TARGET', self.target).replace('OWNER', self.owner).replace('MODE', self.mode)
        if self.mode == 'modern-control':
            html=html.replace('data-testid="compose-btn-send"','aria-label="Отправить"')
        if self.mode == 'startup':
            html = html.replace('<button aria-label="Profile"', '<button disabled aria-label="Profile"', 1)
            html = html.replace('<div id="main">', '<div id="main" hidden>')
            html += '<script>setTimeout(()=>{document.querySelector("#main").hidden=false;document.querySelector("button").disabled=false},1800)</script>'
        if self.mode == 'qr':
            html += '<div data-testid="qrcode">TESTONLY challenge</div>'
        if self.mode == 'captcha':
            html += '<div data-testid="captcha">TESTONLY challenge</div>'
        if self.mode == 'ambiguous':
            html = html.replace('</header>\n        <div class=', '<span data-testid="conversation-info-header-chat-title" title="+79535540146">+79535540146</span></header>\n        <div class=')
        route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)

    def adapter(self):
        from own_test_whatsapp import WhatsAppTestAdapter
        @contextmanager
        def native(profile, stop):
            self.assertEqual(profile, self.registry.svc._profile)
            self.assertTrue(self.registry._lock._is_owned())
            self.assertTrue(self.registry.svc._lock._is_owned())
            self.opens += 1
            try:
                yield self.context
            finally:
                self.closes += 1
        return WhatsAppTestAdapter(self.registry, ENDPOINT, native_factory=native)

    def clicks(self):
        return self.context.pages[0].evaluate('window.clicks')

    def test_delayed_app_profile_is_waited_for_before_owner_check(self):
        page = self.context.new_page()
        page.set_content('''<div id="app">
        <button aria-label="Profile" hidden onclick="document.querySelector('section').hidden=false">Profile</button>
        <section data-testid="profile-drawer" hidden>
        <header data-testid="profile-drawer-header"><span>Profile</span></header>
        <div><span>Phone number</span><span>+1 202 555 0199</span></div>
        <button aria-label="Close" onclick="this.closest('section').hidden=true">Close</button></section>
        </div><script>setTimeout(()=>document.querySelector('button').hidden=false,300)</script>''')
        self.assertEqual(self.adapter()._owner(page), '12025550199')
        self.assertEqual(self.requests, [])

    def test_wait_ui_delayed_target_composer_bounded_and_challenge_aware(self):
        page = self.context.new_page()
        adapter = self.adapter()
        for selector, html in (
                ('#main header span', '<header><span>TESTONLY</span></header>'),
                ('#main footer [role="textbox"]', '<footer><div role="textbox" contenteditable="true"></div></footer>')):
            page.set_content('<div id="main"></div>')
            page.evaluate('(html)=>setTimeout(()=>document.querySelector("#main").innerHTML=html,200)', html)
            self.assertTrue(adapter._wait_one(page, selector, timeout=1000).is_visible())
        page.set_content('<div data-testid="challenge">TESTONLY</div>')
        with self.assertRaisesRegex(RuntimeError, 'challenge'):
            adapter._wait_one(page, '#missing', timeout=1000)
        page.set_content('')
        with self.assertRaisesRegex(RuntimeError, 'unavailable'):
            adapter._wait_one(page, '#missing', timeout=100)
        page.set_content('<i></i><i></i>')
        with self.assertRaisesRegex(RuntimeError, 'ambiguous'):
            adapter._wait_one(page, 'i', timeout=100)
        self.assertEqual(self.requests, [])

    def test_modern_own_header_controls_and_delayed_drawer_read_only(self):
        page = self.context.new_page()
        page.set_content('''<div id="app">
        <button aria-label="Профиль" onclick="setTimeout(()=>document.querySelector('section').hidden=false,1800)">Profile</button>
        <section data-testid="profile-drawer" hidden>
        <header data-testid="profile-drawer-header"><button aria-label="Закрыть" onclick="this.closest('section').hidden=true">Close</button><span>Профиль</span><button>Edit</button></header>
        <div><span>Номер телефона</span><span>+1 202 555 0199</span></div>
        </section></div>''')
        self.assertEqual(self.adapter()._owner(page), '12025550199')
        self.assertFalse(page.locator('section').is_visible())
        self.assertEqual(self.requests, [])

    def test_observed_exact_visible_target_without_title_is_proven_read_only(self):
        page = self.context.new_page()
        for attr in ('', ' title=""'):
            page.set_content('<div id="main"><header><span '
                             'data-testid="conversation-info-header-chat-title"' + attr + '>'
                             '+7 953 554 01 46</span></header></div>')
            self.adapter()._target(page)
        self.assertEqual(self.requests, [])

    def test_target_wrong_title_name_only_wrong_phone_duplicate_or_hidden_refused(self):
        page = self.context.new_page()
        for visible, attr, copies in (
                ('+7 953 554 01 46', ' title="+7 900 000 00 00"', 1),
                ('TESTONLY name', '', 1), ('+7 900 000 00 00', '', 1),
                ('+7 953 554 01 46', '', 2),
                ('+7 953 554 01 46', ' hidden', 1)):
            node = '<span data-testid="conversation-info-header-chat-title"' + attr + '>' + visible + '</span>'
            page.set_content('<div id="main"><header>' + node * copies + '</header></div>')
            with self.assertRaises(RuntimeError):
                self.adapter()._target(page)
        self.assertEqual(self.requests, [])

    def test_own_drawer_wrong_or_duplicate_profile_label_refused_read_only(self):
        page = self.context.new_page()
        for labels in ('<span>Contact info</span>', '<span>Profile</span><span>Profile</span>'):
            page.set_content('''<div id="app"><button aria-label="Profile">Profile</button>
            <section data-testid="profile-drawer"><header data-testid="profile-drawer-header">'''
            + labels + '''</header><div><span>Phone number</span><span>+1 202 555 0199</span></div>
            <button aria-label="Close">Close</button></section></div>''')
            with self.assertRaises(RuntimeError):
                self.adapter()._owner(page)
        self.assertEqual(self.requests, [])

    def test_initial_target_composer_readiness_precedes_profile_action(self):
        self.mode = 'startup'
        result = self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(result['status'], 'accepted')
        self.assertEqual(self.clicks(), 1)

    def test_minimized_own_drawer_does_not_require_pointer_input(self):
        with patch('playwright.sync_api.Locator.click',side_effect=AssertionError('Pointer unavailable while minimized')):
            self.test_modern_own_header_controls_and_delayed_drawer_read_only()

    def test_observed_modern_send_control_works_without_pointer_input(self):
        self.mode='modern-control'
        with patch('playwright.sync_api.Locator.click',side_effect=AssertionError('Pointer unavailable while minimized')):
            self.test_exact_fixture_one_click_new_id_and_cleanup()

    def test_default_sender_requests_headless_and_cleans_up(self):
        from own_test_whatsapp import WhatsAppTestAdapter
        @contextmanager
        def native(profile, stop, *, headless=False):
            self.assertIs(headless, True)
            self.assertTrue(self.registry._lock._is_owned())
            self.assertTrue(self.registry.svc._lock._is_owned())
            self.opens += 1
            try:
                yield self.context
            finally:
                self.closes += 1
        with patch('account_whatsapp_native.native_context', native):
            result = WhatsAppTestAdapter(self.registry, ENDPOINT).send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(result['status'], 'accepted')
        self.assertEqual((self.opens, self.closes), (1, 1))
        self.assertEqual(self.clicks(), 1)

    def test_sender_uses_desktop_layout_in_no_window_context(self):
        adapter=self.adapter();original=adapter._send_page
        def desktop(page,*args):
            self.assertEqual(page.viewport_size,{'width':1440,'height':900})
            return original(page,*args)
        with patch.object(adapter,'_send_page',side_effect=desktop):
            self.assertEqual(adapter.send('whatsapp',IDENT,ENDPOINT,'TESTONLY')['status'],'accepted')

    def test_exact_fixture_one_click_new_id_and_cleanup(self):
        result = self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(result, {'status': 'accepted', 'provider_message_id': 'true_79535540146@c.us_NEW'})
        self.assertEqual(self.clicks(), 1)
        self.assertEqual(self.requests, ['https://web.whatsapp.com/send?phone=79535540146'])
        self.assertEqual((self.opens, self.closes), (1, 1))

    def test_qr_captcha_and_ambiguous_target_never_send(self):
        for mode in ('qr', 'captcha', 'ambiguous'):
            with self.subTest(mode=mode):
                self.mode = mode
                with self.assertRaises(RuntimeError):
                    self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
                self.assertEqual(self.context.pages[-1].evaluate('window.clicks'), 0)

    def test_target_mismatch_never_sends(self):
        self.target = '+7 900 000 00 00'
        with self.assertRaises(RuntimeError):
            self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(self.clicks(), 0)

    def test_fresh_owner_must_match_receipt(self):
        self.owner = '+1 202 555 0111'
        with self.assertRaises(RuntimeError):
            self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(self.clicks(), 0)

    def test_preexisting_duplicate_is_not_success(self):
        self.mode = 'none'
        with self.assertRaises(RuntimeError):
            self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(self.clicks(), 1)

    def test_missing_ack_is_uncertain_without_retry(self):
        self.mode = 'unknown'
        with self.assertRaises(RuntimeError):
            self.adapter().send('whatsapp', IDENT, ENDPOINT, 'TESTONLY')
        self.assertEqual(self.clicks(), 1)


if __name__ == '__main__':
    unittest.main()
