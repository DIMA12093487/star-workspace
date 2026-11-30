"""Offline tests only. Never launches Chrome or accesses WhatsApp."""
import importlib
import sys
import unittest
import base64
import threading
import time
from contextlib import nullcontext
from unittest.mock import patch

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


class FakeLocator:
    def __init__(self, page, selector):
        self.page, self.selector = page, selector

    @property
    def first(self):
        return self

    def is_visible(self):
        if 'canvas' in self.selector:
            return self.page.qr_visible and not self.page.connected.is_set()
        return self.page.connected.is_set()

    def evaluate(self, expression, **kwargs):
        assert 'canvas' in self.selector
        assert expression == '(canvas) => canvas.toDataURL("image/png")'
        if self.page.detached:
            raise RuntimeError('Element detached during QR refresh')
        return self.page.qr_data


class FakePage:
    def __init__(self):
        self.connected = threading.Event()
        self.qr_visible = True
        self.detached = False
        self.qr_data = 'data:image/png;base64,' + base64.b64encode(PNG).decode()
        self.calls = []

    def set_default_timeout(self, value):
        self.calls.append(('timeout', value))

    def goto(self, url, **kwargs):
        self.calls.append(('goto', url, kwargs))

    def locator(self, selector):
        allowed = ('[data-ref] canvas', '[data-testid="qrcode"] canvas',
                   '#app [data-testid="new-chat-button"]',
                   '#app [data-icon="new-chat-outline"]',
                   '#app button[aria-label="New chat"]',
                   '#app button[aria-label="Новый чат"]')
        assert selector in allowed, 'Forbidden DOM access: ' + selector
        self.calls.append(('locator', selector))
        return FakeLocator(self, selector)


class FakeContext:
    def __init__(self):
        self.pages = [FakePage()]
        self.closed = threading.Event()

    def close(self):
        self.closed.set()


class FakePlaywright:
    def __init__(self):
        self.chromium = self
        self.context = FakeContext()
        self.launches = []
        self.owner = None

    def __enter__(self):
        self.owner = threading.get_ident()
        return self

    def __exit__(self, *args):
        assert self.owner == threading.get_ident()

    def launch_persistent_context(self, profile, **kwargs):
        assert self.owner == threading.get_ident()
        self.launches.append((profile, kwargs))
        return self.context


def wait_phase(connector, phase):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if connector.status()['phase'] == phase:
            return
        time.sleep(.005)
    raise AssertionError('Expected ' + phase + ', got ' + repr(connector.status()))


class WorkerTests(unittest.TestCase):
    def make_connector(self, **kwargs):
        import account_whatsapp as wa
        fake = FakePlaywright()
        connector = wa.WhatsAppConnector(playwright_factory=lambda: fake,
                                         profile_guard=lambda: nullcontext(),
                                         poll_interval=.005, **kwargs)
        self.addCleanup(connector.cancel)
        return connector, fake

    def test_disappearing_qr_is_not_served_while_waiting_for_app(self):
        connector, fake = self.make_connector()
        connector.start()
        wait_phase(connector, 'qr_ready')
        fake.context.pages[0].qr_visible = False
        wait_phase(connector, 'starting')
        self.assertIsNone(connector.qr_png())
        self.assertFalse(connector.status()['session_detected'])

    def test_canvas_detach_during_login_is_retried_without_stale_qr(self):
        connector, fake = self.make_connector()
        connector.start()
        wait_phase(connector, 'qr_ready')
        fake.context.pages[0].detached = True
        wait_phase(connector, 'starting')
        self.assertIsNone(connector.qr_png())
        fake.context.pages[0].connected.set()
        wait_phase(connector, 'connected')

    def test_invalid_canvas_data_clears_previous_qr(self):
        connector, fake = self.make_connector()
        connector.start()
        wait_phase(connector, 'qr_ready')
        fake.context.pages[0].qr_data = 'data:image/png;base64,not-valid'
        wait_phase(connector, 'starting')
        self.assertIsNone(connector.qr_png())

    def test_cancel_clears_qr_and_closes_owned_context(self):
        connector, fake = self.make_connector()
        connector.start()
        wait_phase(connector, 'qr_ready')
        self.assertEqual(connector.cancel()['phase'], 'disconnected')
        self.assertIsNone(connector.qr_png())
        self.assertTrue(fake.context.closed.wait(2))
        self.assertEqual(connector.status()['phase'], 'disconnected')

    def test_qr_wait_expires_without_indefinite_polling(self):
        connector, fake = self.make_connector(timeout_seconds=.08)
        connector.start()
        wait_phase(connector, 'expired')
        self.assertIsNone(connector.qr_png())
        self.assertTrue(fake.context.closed.wait(2))

    def test_browser_conflict_is_readable_and_never_exposes_exception(self):
        connector, fake = self.make_connector()
        def fail(*args, **kwargs):
            raise RuntimeError('ProcessSingleton: profile in use SECRET_PHONE')
        fake.launch_persistent_context = fail
        connector.start()
        wait_phase(connector, 'error')
        self.assertIn('профиль', connector.status()['message'].lower())
        self.assertNotIn('SECRET', repr(connector.status()))

    def test_existing_chrome_session_conflict_has_specific_guidance(self):
        connector, fake = self.make_connector()
        def fail(*args, **kwargs):
            raise RuntimeError('Opening in existing browser session.')
        fake.launch_persistent_context = fail
        connector.start()
        wait_phase(connector, 'error')
        self.assertIn('уже занят', connector.status()['message'])

    def test_restored_session_connects_without_qr_capture(self):
        connector, fake = self.make_connector()
        fake.context.pages[0].connected.set()
        connector.start()
        wait_phase(connector, 'connected')
        self.assertIsNone(connector.qr_png())
        self.assertTrue(fake.context.closed.wait(2))

    def test_cancel_during_launch_prevents_stale_publish_and_duplicate_launch(self):
        connector, fake = self.make_connector()
        entered, release = threading.Event(), threading.Event()
        original_launch = fake.launch_persistent_context
        def blocked(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise RuntimeError('Test launch gate timed out')
            return original_launch(*args, **kwargs)
        fake.launch_persistent_context = blocked
        connector.start()
        self.assertTrue(entered.wait(2))
        try:
            self.assertEqual(connector.cancel()['phase'], 'disconnected')
            self.assertEqual(connector.start()['phase'], 'disconnected')
        finally:
            release.set()
        self.assertTrue(fake.context.closed.wait(2))
        self.assertEqual(len(fake.launches), 1)
        self.assertEqual(connector.status()['phase'], 'disconnected')
        self.assertIsNone(connector.qr_png())

    def test_navigation_failure_closes_context_and_hides_sensitive_details(self):
        connector, fake = self.make_connector()
        def fail(*args, **kwargs):
            raise RuntimeError('Navigation SECRET_TOKEN')
        fake.context.pages[0].goto = fail
        connector.start()
        wait_phase(connector, 'error')
        self.assertTrue(fake.context.closed.wait(2))
        self.assertNotIn('SECRET', repr(connector.status()))

    def test_explicit_start_captures_only_qr_then_detects_session(self):
        import account_whatsapp as wa
        fake = FakePlaywright()
        connector = wa.WhatsAppConnector(playwright_factory=lambda: fake,
                                         profile_guard=lambda: nullcontext(),
                                         poll_interval=.005)
        self.addCleanup(connector.cancel)
        self.assertEqual(connector.start()['phase'], 'starting')
        wait_phase(connector, 'qr_ready')
        self.assertEqual(connector.qr_png(), PNG)
        connector.start()  # Does not open the same profile twice.
        self.assertEqual(len(fake.launches), 1)
        fake.context.pages[0].connected.set()
        wait_phase(connector, 'connected')
        self.assertTrue(fake.context.closed.wait(2))
        self.assertIsNone(connector.qr_png())
        self.assertFalse(connector.status()['identity_verified'])
        self.assertTrue(connector.status()['session_detected'])
        self.assertFalse(connector.status()['outbound_allowed'])
        profile, options = fake.launches[0]
        self.assertEqual(profile, 'C:/Users/coolf/AppData/Local/repustar-whatsapp-browser')
        self.assertEqual(options['channel'], 'chrome')
        self.assertIs(options['headless'], True)
        self.assertNotEqual(fake.owner, threading.get_ident())
        self.assertIn(('goto', 'https://web.whatsapp.com/',
                       {'wait_until': 'domcontentloaded', 'timeout': 30000}),
                      fake.context.pages[0].calls)


class ProfileGuardTests(unittest.TestCase):
    def test_os_lock_rejects_second_connector_and_releases_after_exit(self):
        import os
        import tempfile
        import account_whatsapp as wa
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as profile:
            with patch.object(wa, '_PROFILE', profile):
                with wa._profile_guard():
                    with self.assertRaises(wa.ProfileInUse):
                        with wa._profile_guard():
                            self.fail('Second owner acquired profile')
                with wa._profile_guard():
                    pass


class PassiveContractTests(unittest.TestCase):
    def test_module_functions_delegate_to_injected_offline_connector(self):
        import account_whatsapp as wa
        fake = FakePlaywright()
        connector = wa.WhatsAppConnector(playwright_factory=lambda: fake,
                                         profile_guard=lambda: nullcontext(),
                                         poll_interval=.005)
        with patch.object(wa, '_connector', connector):
            try:
                self.assertEqual(wa.start()['phase'], 'starting')
                wait_phase(connector, 'qr_ready')
                self.assertEqual(wa.status()['provider'], 'whatsapp')
                self.assertEqual(wa.qr_png(), PNG)
                self.assertEqual(wa.cancel()['phase'], 'disconnected')
                self.assertIsNone(wa.qr_png())
                self.assertTrue(fake.context.closed.wait(2))
            finally:
                connector.cancel()

    def test_import_status_and_qr_are_passive(self):
        sys.modules.pop('account_whatsapp', None)
        with patch('threading.Thread.start', side_effect=AssertionError('thread started')):
            try:
                wa = importlib.import_module('account_whatsapp')
            except ModuleNotFoundError:
                self.fail('WhatsApp connector module is missing')
            result = wa.status()
            self.assertEqual(result['provider'], 'whatsapp')
            self.assertEqual(result['phase'], 'disconnected')
            self.assertFalse(result['outbound_allowed'])
            self.assertFalse(result['identity_verified'])
            self.assertIsNone(wa.qr_png())
            result['phase'] = 'connected'
            self.assertEqual(wa.status()['phase'], 'disconnected')
            self.assertEqual(wa.cancel()['phase'], 'disconnected')


if __name__ == '__main__':
    unittest.main()
