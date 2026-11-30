"""Offline facade tests: fake auth providers, no real login or mail access."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from test_account_email import CONFIG


class FakeConnector:
    def __init__(self, name, events):
        self.name = name
        self.events = events
        self.phase = 'disconnected'

    def status(self):
        state = dict(phase=self.phase, outbound_allowed=True, conversations_allowed=True)
        if self.name == 'oauth':
            state['oauth_providers'] = [dict(id='google', name='Google / Gmail', available=True)]
        return state

    def start(self, payload):
        self.events.append((self.name, 'start', set(payload)))
        self.phase = 'checking' if self.name == 'manual' else 'waiting'
        return dict(self.status(), **({'authorization_url': 'https://accounts.google.com/o/oauth2/auth'} if self.name == 'oauth' else {}))

    def cancel(self):
        self.events.append((self.name, 'cancel'))
        if self.phase != 'connected' or self.name != 'oauth':
            self.phase = 'disconnected'
        return self.status()


class EmailConnectionTests(unittest.TestCase):
    def make_connector(self, path):
        from account_email_connection import EmailConnectionConnector
        events = []
        oauth = FakeConnector('oauth', events)
        manual = FakeConnector('manual', events)
        return EmailConnectionConnector(path, oauth=oauth, manual=manual), oauth, manual, events

    def test_explicit_manual_dispatch_and_capabilities(self):
        self.assertIsNotNone(importlib.util.find_spec('account_email_connection'), 'Email connection facade is missing')
        with tempfile.TemporaryDirectory() as directory:
            connector, oauth, manual, events = self.make_connector(Path(directory)/'slot')
            self.assertTrue(connector.status()['manual_supported'])
            self.assertEqual(events, [])
            result = connector.start(dict(CONFIG, method='manual'))
            self.assertEqual(events, [('oauth', 'cancel'), ('manual', 'start', set(CONFIG))])
            self.assertEqual(result['method'], 'manual')
            self.assertTrue(result['manual_supported'])
            self.assertEqual(result['oauth_providers'], oauth.status()['oauth_providers'])
            self.assertFalse(result['outbound_allowed'])
            self.assertFalse(result['conversations_allowed'])
            self.assertNotIn(CONFIG['password'], repr(connector.__dict__))
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_connected_identity_cannot_be_replaced_by_other_method(self):
        with tempfile.TemporaryDirectory() as directory:
            connector, oauth, manual, events = self.make_connector(directory)
            oauth.phase = 'connected'
            with self.assertRaises(ValueError):
                connector.start(dict(CONFIG, method='manual'))
            self.assertEqual(connector.status()['method'], 'oauth')
            self.assertEqual(events, [])
            oauth.phase = 'disconnected'
            connector.start(dict(CONFIG, method='manual'))
            manual.phase = 'connected'
            events.clear()
            with self.assertRaises(ValueError):
                connector.start({'provider': 'google'})
            self.assertEqual(connector.status()['method'], 'manual')
            self.assertEqual(events, [])

    def test_cancel_stops_both_and_oauth_payload_remains_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            connector, oauth, manual, events = self.make_connector(directory)
            connector.start(dict(CONFIG, method='manual'))
            events.clear()
            state = connector.cancel()
            self.assertEqual(events, [('manual', 'cancel'), ('oauth', 'cancel')])
            self.assertEqual(state['phase'], 'disconnected')
            self.assertEqual(state['method'], 'manual')
            events.clear()
            result = connector.start({'provider': 'google'})
            self.assertEqual(events, [('manual', 'cancel'), ('oauth', 'start', {'provider'})])
            self.assertEqual(result['method'], 'oauth')
            self.assertIn('authorization_url', result)
            self.assertNotIn('authorization_url', connector.status())
            oauth.phase = 'connected'
            self.assertEqual(connector.cancel()['phase'], 'connected')
            self.assertIsNone(connector.qr_png())
            self.assertIsNone(connector.avatar())

    def test_pending_methods_switch_only_on_explicit_start(self):
        with tempfile.TemporaryDirectory() as directory:
            connector, oauth, manual, events = self.make_connector(directory)
            connector.start({'provider': 'google'})
            events.clear()
            self.assertEqual(connector.status()['method'], 'oauth')
            self.assertEqual(events, [])
            connector.start(dict(CONFIG, method='manual'))
            self.assertEqual(events, [('oauth', 'cancel'), ('manual', 'start', set(CONFIG))])
            events.clear()
            self.assertEqual(connector.status()['method'], 'manual')
            self.assertEqual(events, [])
            connector.start({'provider': 'google'})
            self.assertEqual(events, [('manual', 'cancel'), ('oauth', 'start', {'provider'})])

    def test_oauth_completion_racing_cancel_cannot_be_hidden_by_manual(self):
        with tempfile.TemporaryDirectory() as directory:
            connector, oauth, manual, events = self.make_connector(directory)
            oauth.phase = 'waiting'
            def completed_cancel():
                oauth.phase = 'connected'
                return oauth.status()
            oauth.cancel = completed_cancel
            with self.assertRaises(ValueError):
                connector.start(dict(CONFIG, method='manual'))
            self.assertEqual(connector.status()['method'], 'oauth')
            self.assertEqual(connector.status()['phase'], 'connected')
            self.assertEqual(events, [])

    def test_strict_validation_rejects_implicit_manual_and_unknown_fields(self):
        from account_email_connection import validate_config
        invalid = [CONFIG, {}, {'method': 'oauth', 'provider': 'google'},
                   {'method': 'manual', 'provider': 'google'},
                   dict(CONFIG, method='manual', provider='google')]
        invalid += [dict(CONFIG, method='manual', **change) for change in (
            {'smtp_port': 25}, {'imap_port': 143}, {'smtp_port': True},
            {'imap_host': 'https://imap.example.com'}, {'email': 'bad'},
            {'password': ''}, {'smtp_host': 'host\\r\\nprivate'}, {'extra': 'no'})]
        with tempfile.TemporaryDirectory() as directory:
            connector, oauth, manual, events = self.make_connector(directory)
            for payload in invalid:
                with self.subTest(fields=set(payload)), self.assertRaises(ValueError):
                    connector.start(payload)
            self.assertEqual(events, [])
        for provider in ('google', 'yandex', 'mailru'):
            self.assertEqual(validate_config({'provider': provider}), {'provider': provider})
        payload = dict(CONFIG, method='manual')
        self.assertEqual(validate_config(payload), payload)
        self.assertEqual(payload['password'], CONFIG['password'])

    def test_real_manual_connector_retains_no_secret_or_config_on_disk(self):
        from account_email import EmailConnector
        from account_email_connection import EmailConnectionConnector
        class IMAP:
            def __init__(self, *args, **kwargs): pass
            def login(self, *args): return 'OK', []
            def logout(self): pass
        class SMTP:
            def __init__(self, *args, **kwargs): pass
            def ehlo(self): pass
            def starttls(self, **kwargs): pass
            def login(self, *args): pass
            def quit(self): pass
        with tempfile.TemporaryDirectory() as directory:
            manual = EmailConnector(imap_factory=IMAP, smtp_factory=SMTP)
            connector = EmailConnectionConnector(Path(directory)/'slot', oauth=FakeConnector('oauth', []), manual=manual)
            self.addCleanup(connector.cancel)
            connector.start(dict(CONFIG, method='manual'))
            manual._thread.join(3)
            self.assertFalse(manual._thread.is_alive())
            state = connector.status()
            self.assertEqual(state['phase'], 'connected')
            self.assertEqual(state['email'], CONFIG['email'])
            self.assertNotIn(CONFIG['password'], repr(connector.__dict__))
            self.assertNotIn(CONFIG['password'], repr(manual.__dict__))
            self.assertNotIn('imap_host', state)
            self.assertEqual(list(Path(directory).iterdir()), [])
            reloaded = EmailConnectionConnector(Path(directory)/'slot', oauth=FakeConnector('oauth', []))
            self.assertEqual(reloaded.status()['phase'], 'disconnected')

    def test_oauth_receipt_survives_cancel_and_restart_without_tokens(self):
        import json
        from account_email_oauth import EmailOAuthConnector
        from account_email_connection import EmailConnectionConnector
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory)/'slot'
            slot.mkdir()
            receipt = dict(sub='fixture', email='owner@example.com', email_verified=True, name='Owner')
            path = slot/'identity.json'
            path.write_text(json.dumps(receipt), encoding='utf-8')
            before = path.read_bytes()
            connector = EmailConnectionConnector(slot, oauth=EmailOAuthConnector(slot, client_path=Path(directory)/'missing'))
            self.assertEqual(connector.status()['method'], 'oauth')
            self.assertEqual(connector.cancel()['email'], receipt['email'])
            with self.assertRaises(ValueError):
                connector.start(dict(CONFIG, method='manual'))
            self.assertEqual(path.read_bytes(), before)
            reloaded = EmailConnectionConnector(slot, oauth=EmailOAuthConnector(slot, client_path=Path(directory)/'missing'))
            self.assertEqual(reloaded.status()['email'], receipt['email'])


class EmailConnectionHTTPTests(unittest.TestCase):
    # Reuse an in-memory HTTP handler harness; no listening sockets or server restart.
    from test_account_multi_http import MultiRoutes as _Harness
    setUp = _Harness.setUp
    request = _Harness.request
    del _Harness

    def test_explicit_manual_start_is_guarded_and_sanitized(self):
        import json
        base = '/api/account-connections/email/accounts'
        ident = json.loads(self.request(base, 'POST', {})[1])['id']
        service = self.services[ident]
        service.status = lambda: dict(phase='checking', method='manual', manual_supported=True,
                                      password=CONFIG['password'], imap_host=CONFIG['imap_host'],
                                      oauth_providers=[], outbound_allowed=True, conversations_allowed=True)
        start = base+'/'+ident+'/start'
        payload = dict(CONFIG, method='manual')
        self.assertEqual(self.request(start, 'POST', payload, origin=None)[0], 403)
        self.assertEqual(self.request(start, 'POST', dict(payload, smtp_port=25))[0], 400)
        self.assertEqual(self.request(start, 'POST', dict(payload, provider='google'))[0], 400)
        self.assertEqual(service.calls, [])
        code, raw, _ = self.request(start, 'POST', payload)
        self.assertEqual(code, 200)
        self.assertEqual(service.calls, [('start', (payload,))])
        state = json.loads(raw)
        self.assertEqual(state['method'], 'manual')
        self.assertTrue(state['manual_supported'])
        self.assertFalse(state['outbound_allowed'])
        self.assertFalse(state['conversations_allowed'])
        self.assertNotIn(CONFIG['password'].encode(), raw)
        self.assertNotIn(b'imap_host', raw)
        state = json.loads(self.request(base+'/'+ident+'/status')[1])
        self.assertTrue(state['manual_supported'])
        from pathlib import Path
        metadata = (Path(self.temp.name)/'accounts.json').read_text()
        self.assertNotIn(CONFIG['password'], metadata)
        self.assertNotIn('method', metadata)

    def test_default_registry_uses_email_connection_facade(self):
        from account_registry import AccountRegistry
        from account_email_connection import EmailConnectionConnector
        with tempfile.TemporaryDirectory() as directory:
            registry = AccountRegistry(directory, include_legacy=False)
            slot = registry.create('email')
            self.assertIsInstance(registry.service('email', slot['id']), EmailConnectionConnector)
            self.assertTrue(slot['manual_supported'])
            self.assertFalse(slot['conversations_allowed'])
            registry.cancel()

    def test_sanitizer_rejects_unknown_method_and_non_boolean_capability(self):
        import server
        state = server.account_connection_response('email', dict(method='secret', manual_supported='yes'))
        self.assertNotIn('method', state)
        self.assertIs(state['manual_supported'], False)


if __name__ == '__main__':
    unittest.main()
