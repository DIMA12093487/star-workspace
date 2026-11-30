"""Synthetic own-profile UI only; no browser, network or login."""
import unittest
from contextlib import nullcontext
from unittest.mock import patch

import account_whatsapp as wa
from test_account_whatsapp import FakePlaywright, PNG


class Node:
    def __init__(self, page, kind):
        self.page, self.kind = page, kind

    @property
    def first(self):
        return self

    def filter(self, **kwargs):
        return self

    def is_visible(self):
        return self.page.visible(self.kind)

    def wait_for(self, **kwargs):
        self.page.bounded(kwargs)
        if not self.is_visible():
            raise TimeoutError('synthetic absent panel')

    def evaluate(self, expression, **kwargs):
        self.page.bounded(kwargs)
        if self.kind == 'button':
            assert expression == '(e)=>e.click()'
            self.page.opened = True
        return None  # Legacy fixture: no modern drawer.

    def click(self, **kwargs):
        self.page.bounded(kwargs)
        self.page.opened = True

    def locator(self, selector):
        self.page.calls.append((self.kind, selector))
        if self.kind == 'panel' and selector.startswith('img'):
            return Node(self.page, 'avatar')
        if self.kind in ('name-label', 'phone-label'):
            return Node(self.page, self.kind.replace('-label', '-value'))
        raise AssertionError('Unexpected scoped access')

    def inner_text(self, **kwargs):
        self.page.bounded(kwargs)
        return {'name-value': 'Synthetic Owner', 'phone-value': '+123456789'}[self.kind]

    def get_by_text(self, text, **kwargs):
        return Node(self.page, 'name-label' if text in ('Your name', 'Ваше имя') else 'phone-label')

    def screenshot(self, **kwargs):
        self.page.bounded(kwargs)
        return self.page.png


class OwnPage:
    def __init__(self, panel=True, metadata=True, png=PNG):
        self.panel, self.metadata, self.png = panel, metadata, png
        self.opened = False
        self.calls = []

    def bounded(self, options):
        assert 0 < options['timeout'] <= 5000

    def visible(self, kind):
        return kind == 'button' or (self.opened and self.panel and
            (kind == 'panel' or self.metadata))

    def get_by_text(self, *args, **kwargs):
        return Node(self, 'heading')

    def locator(self, selector):
        self.calls.append(('page', selector))
        if 'button' in selector:
            return Node(self, 'button')
        if 'drawer-left' in selector:
            return Node(self, 'panel')
        raise AssertionError('Forbidden unscoped DOM read')


class SelfProfileTests(unittest.TestCase):
    def test_reads_observed_self_profile_without_verifying_identity(self):
        connector = wa.WhatsAppConnector()
        data, png = connector._read_self_profile(OwnPage())
        self.assertEqual(data, {'profile_observed': True, 'name': 'Synthetic Owner', 'phone': '+123456789'})
        self.assertEqual(png, PNG)
        self.assertFalse(connector.status()['identity_verified'])

    def test_module_avatar_delegates_passively_for_legacy_slot(self):
        connector = wa.WhatsAppConnector()
        connector._avatar = PNG
        with patch.object(wa, '_connector', connector):
            self.assertEqual(wa.avatar(), PNG)
            wa.cancel()
            self.assertIsNone(wa.avatar())

    def test_no_panel_or_metadata_and_failure_are_optional(self):
        connector = wa.WhatsAppConnector()
        for page in (OwnPage(panel=False), OwnPage(metadata=False)):
            self.assertEqual(connector._read_self_profile(page), ({}, None))
        with patch.object(OwnPage, 'locator', side_effect=RuntimeError('PRIVATE')):
            self.assertEqual(connector._read_self_profile(OwnPage()), ({}, None))

    def test_invalid_or_oversize_avatar_never_leaves_connector(self):
        for png in (b'not PNG', b'\x89PNG\r\n\x1a\n' + b'x' * 2_000_000):
            data, image = wa.WhatsAppConnector()._read_self_profile(OwnPage(png=png))
            self.assertTrue(data['profile_observed'])
            self.assertIsNone(image)

    def test_collection_is_bounded_and_cancellation_stops_it(self):
        connector = wa.WhatsAppConnector()
        connector.cancel()
        page = OwnPage()
        self.assertEqual(connector._read_self_profile(page), ({}, None))
        self.assertFalse(page.opened)
        connector._stop.clear()
        with patch.object(wa.time, 'monotonic', side_effect=[0, 6]):
            self.assertEqual(connector._read_self_profile(OwnPage()), ({}, None))

    def make_connected(self):
        fake = FakePlaywright()
        fake.context.pages[0].connected.set()
        connector = wa.WhatsAppConnector(playwright_factory=lambda: fake,
                                         profile_guard=lambda: nullcontext())
        self.addCleanup(connector.cancel)
        return connector, fake

    def test_worker_publishes_optional_metadata_and_cancel_start_clear_it(self):
        connector, fake = self.make_connected()
        observed = ({'profile_observed': True, 'name': 'Synthetic Owner', 'phone': '+123456789'}, PNG)
        with patch.object(connector, '_read_self_profile', return_value=observed) as collect:
            connector.start()
            connector._thread.join(2)
            collect.assert_called_once_with(fake.context.pages[0])
        state = connector.status()
        self.assertEqual(state['name'], 'Synthetic Owner')
        self.assertTrue(state['profile_observed'])
        self.assertFalse(state['identity_verified'])
        self.assertFalse(state['outbound_allowed'])
        self.assertFalse(state['conversations_allowed'])
        self.assertEqual(connector.avatar(), PNG)
        with patch.object(connector, '_run'):
            connector.start()
            connector._thread.join(2)
        self.assertNotIn('name', connector.status())
        self.assertIsNone(connector.avatar())
        with patch.object(connector, '_read_self_profile', return_value=observed):
            connector.start()
            connector._thread.join(2)
        connector.cancel()
        self.assertNotIn('name', connector.status())
        self.assertFalse(connector.status()['profile_observed'])
        self.assertIsNone(connector.avatar())

    def test_worker_collection_failure_still_connects(self):
        connector, fake = self.make_connected()
        with patch.object(connector, '_read_self_profile', side_effect=RuntimeError('PRIVATE')):
            connector.start()
            connector._thread.join(2)
        self.assertEqual(connector.status()['phase'], 'connected')
        self.assertNotIn('PRIVATE', repr(connector.status()))
        self.assertNotIn('name', connector.status())
        self.assertTrue(fake.context.closed.is_set())

    def test_cancel_during_collection_cannot_republish_metadata(self):
        connector, _ = self.make_connected()
        def collect(page):
            connector.cancel()
            return {'profile_observed': True, 'name': 'Stale'}, PNG
        with patch.object(connector, '_read_self_profile', side_effect=collect):
            connector.start()
            connector._thread.join(2)
        self.assertEqual(connector.status()['phase'], 'disconnected')
        self.assertNotIn('name', connector.status())
        self.assertIsNone(connector.avatar())


class SanitizerTests(unittest.TestCase):
    def test_wa_accepts_only_gated_name_phone_and_local_avatar(self):
        import server
        snapshot = dict(phase='connected', profile_observed=True, name='Synthetic Owner',
                        phone='+123456789', avatar_available=True, identity_verified=True,
                        username='testonly.owner', email='not_allowed', user_id=42,
                        avatar_url='https://untrusted.invalid/image', outbound_allowed=True)
        value = server.account_connection_response('whatsapp', snapshot, 'a' * 32)
        self.assertEqual(value['name'], 'Synthetic Owner')
        self.assertEqual(value['phone'], '+123456789')
        self.assertTrue(value['profile_observed'])
        self.assertFalse(value['identity_verified'])
        self.assertFalse(value['outbound_allowed'])
        self.assertFalse(value['conversations_allowed'])
        self.assertEqual(value['avatar_url'], '/api/account-connections/whatsapp/accounts/' + 'a' * 32 + '/avatar')
        self.assertEqual(value['username'], 'testonly.owner')
        for key in ('email', 'user_id'):
            self.assertNotIn(key, value)
        for gate in (False, None, 1, 'true'):
            value = server.account_connection_response('whatsapp', dict(snapshot, profile_observed=gate), 'a' * 32)
            for key in ('name', 'phone', 'username', 'avatar_url'):
                self.assertNotIn(key, value)
        for phase in ('starting', 'error', 'disconnected'):
            value = server.account_connection_response('whatsapp', dict(snapshot, phase=phase), 'a' * 32)
            for key in ('name', 'phone', 'username', 'avatar_url'):
                self.assertNotIn(key, value)
        value = server.account_connection_response('whatsapp', dict(snapshot, avatar_available=False), 'a' * 32)
        self.assertNotIn('avatar_url', value)
        value = server.account_connection_response('whatsapp', snapshot)
        self.assertNotIn('avatar_url', value)

    def test_local_avatar_http_endpoint_serves_only_bounded_png(self):
        import json
        import test_account_multi_http as http
        harness = http.MultiRoutes('test_create_list_explicit_start_and_local_avatar')
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        base = '/api/account-connections/whatsapp/accounts'
        code, raw, _ = harness.request(base, 'POST', {})
        self.assertEqual(code, 201)
        ident = json.loads(raw)['id']
        service = harness.services[ident]
        service.status = lambda: dict(phase='connected', profile_observed=True,
                                      identity_verified=False, name='Synthetic Owner', avatar_available=True)
        png = http.FakeService().avatar()  # Valid generated PNG; cache verifies CRC.
        service.avatar = lambda: png
        code, raw, _ = harness.request(base + '/' + ident + '/status')
        self.assertEqual(code, 200)
        url = json.loads(raw)['avatar_url']
        code, raw, headers = harness.request(url)
        self.assertEqual(code, 200)
        self.assertEqual(raw, png)
        self.assertIn(b'image/png', headers)
        self.assertIn(b'no-store', headers)
        for image in (None, b'not PNG', b'\x89PNG\r\n\x1a\n' + b'x' * 2_000_000):
            service.avatar = lambda: image
            self.assertEqual(harness.request(url)[0], 404)

    def test_observation_does_not_unlock_other_providers_or_invalid_values(self):
        import server
        for provider in ('telegram', 'email'):
            value = server.account_connection_response(provider, dict(phase='connected', profile_observed=True, name='Unverified', phone='+123', identity_verified=False))
            self.assertNotIn('name', value)
            self.assertNotIn('phone', value)
            self.assertNotIn('profile_observed', value)
        value = server.account_connection_response('whatsapp', dict(phase='connected', profile_observed=True, name='bad\nname', phone=['invalid']))
        self.assertNotIn('name', value)
        self.assertNotIn('phone', value)


if __name__ == '__main__':
    unittest.main()
