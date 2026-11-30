"""TEST ONLY: fake OAuth client, temporary home, no external requests."""
import json
from pathlib import Path
import tempfile
import unittest


class GoogleAuthUITests(unittest.TestCase):
    def make_service(self, **kwargs):
        from google_auth_ui import GoogleAuthService, _GoogleFlow
        from types import SimpleNamespace
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        scopes = ['https://www.googleapis.com/auth/spreadsheets']
        config = {'installed': {'client_id': 'TESTONLY-client', 'client_secret': 'TESTONLY-secret',
                  'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
                  'token_uri': 'https://oauth2.googleapis.com/token'}}
        old = json.dumps({'client_id': 'TESTONLY-client', 'refresh_token': 'TESTONLY-old', 'scopes': scopes}).encode()
        (home / 'google_client_secret.json').write_text(json.dumps(config))
        (home / 'google_token.json').write_bytes(old)
        calls = []
        class FakeFlow(_GoogleFlow):
            def fetch_token(self, *, code, timeout):
                calls.append(code)
                data = dict(token='TESTONLY-access', refresh_token='TESTONLY-new', scopes=list(self.scopes),
                    client_id='TESTONLY-client', client_secret='TESTONLY-secret', token_uri='https://oauth2.googleapis.com/token')
                self.credentials = SimpleNamespace(**data, granted_scopes=list(self.scopes),
                    to_json=lambda: json.dumps(data))
        def seal(raw, path):
            self.assertEqual(raw, old)
            path.write_bytes(b'TESTONLY-SEALED')
        service = GoogleAuthService(home=home, flow_factory=FakeFlow,
            verifier=kwargs.pop('verifier', lambda creds: True), sealer=seal, **kwargs)
        self.addCleanup(service.close)
        return service, home, old, calls

    def callback(self, service, query=None, headers=None, path=None):
        from urllib.parse import parse_qs, urlsplit, urlencode
        import http.client
        result = service.start()
        auth = parse_qs(urlsplit(result['authorization_url']).query)
        redirect = urlsplit(auth['redirect_uri'][0])
        query = {'state': auth['state'][0], 'code': 'TESTONLY-code'} if query is None else query
        connection = http.client.HTTPConnection('127.0.0.1', redirect.port, timeout=3)
        connection.request('GET', (path or redirect.path) + '?' + urlencode(query), headers=headers or {})
        response = connection.getresponse()
        body = response.read().decode()
        result = response.status, dict(response.getheaders()), body
        connection.close()
        return result

    def test_successful_callback_verifies_then_atomically_replaces_original_token(self):
        service, home, old, calls = self.make_service()
        code, headers, body = self.callback(service)
        self.assertEqual(code, 200)
        self.assertEqual(calls, ['TESTONLY-code'])
        self.assertEqual(service.status()['phase'], 'connected')
        new = json.loads((home / 'google_token.json').read_text())
        self.assertEqual(new['refresh_token'], 'TESTONLY-new')
        self.assertEqual(new['scopes'], json.loads(old)['scopes'])
        self.assertEqual(new['type'], 'authorized_user')
        self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.assertNotIn('TESTONLY', body)
        self.assertEqual(len(list(home.glob('*.dpapi'))), 1)
        self.assertFalse(list(home.glob('*.tmp')))

    def test_explicit_start_binds_loopback_without_exposing_session_in_status(self):
        from google_auth_ui import GoogleAuthService
        from urllib.parse import parse_qs, urlsplit
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = {'installed': {'client_id': 'TESTONLY-client', 'client_secret': 'TESTONLY-secret',
                      'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
                      'token_uri': 'https://oauth2.googleapis.com/token'}}
            (home / 'google_client_secret.json').write_text(json.dumps(config))
            (home / 'google_token.json').write_text(json.dumps({'client_id': 'TESTONLY-client',
                'scopes': ['https://www.googleapis.com/auth/spreadsheets'], 'refresh_token': 'TESTONLY-old'}))
            service = GoogleAuthService(home=home)
            self.addCleanup(service.close)
            self.assertEqual(service.status()['phase'], 'disconnected')
            result = service.start()
            self.assertEqual(result['phase'], 'waiting')
            query = parse_qs(urlsplit(result['authorization_url']).query)
            self.assertEqual(query['code_challenge_method'], ['S256'])
            self.assertGreaterEqual(len(query['code_challenge'][0]), 43)
            self.assertEqual(urlsplit(query['redirect_uri'][0]).hostname, '127.0.0.1')
            self.assertNotIn('authorization_url', service.status())
            self.assertEqual(service.start()['authorization_url'], result['authorization_url'])

    def test_wrong_state_and_wrong_path_do_not_consume_session(self):
        service, home, old, calls = self.make_service()
        self.assertEqual(self.callback(service, {'state': 'TESTONLY-wrong', 'code': 'TESTONLY-secret-code'})[0], 400)
        self.assertEqual(service.status()['phase'], 'waiting')
        self.assertEqual(self.callback(service, path='/wrong')[0], 400)
        self.assertEqual((home / 'google_token.json').read_bytes(), old)
        self.assertEqual(calls, [])
        self.assertEqual(self.callback(service)[0], 200)

    def test_denied_or_missing_code_never_exchanges_or_writes(self):
        from urllib.parse import parse_qs, urlsplit
        for extra in ({}, {'error': 'TESTONLY-sensitive-error'}):
            with self.subTest(extra=extra):
                service, home, old, calls = self.make_service()
                state = parse_qs(urlsplit(service.start()['authorization_url']).query)['state'][0]
                response = self.callback(service, dict(state=state, **extra))
                self.assertEqual(response[0], 400)
                self.assertEqual(service.status()['phase'], 'failed')
                self.assertEqual((home / 'google_token.json').read_bytes(), old)
                self.assertEqual(calls, [])
                self.assertNotIn('TESTONLY', response[2])

    def test_failed_verifier_preserves_old_token_and_redacts_errors(self):
        import contextlib
        import io
        def reject(creds):
            raise RuntimeError('TESTONLY-SECRET-token-code-state')
        service, home, old, calls = self.make_service(verifier=reject)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            response = self.callback(service)
        self.assertEqual(response[0], 400)
        self.assertEqual(output.getvalue(), '')
        self.assertNotIn('TESTONLY', response[2] + json.dumps(service.status()))
        self.assertEqual((home / 'google_token.json').read_bytes(), old)
        self.assertFalse(list(home.glob('*.dpapi')))
        self.assertFalse(list(home.glob('*.tmp')))

    def test_expiry_then_later_start_replaces_only_expired_session(self):
        now = [1.0]
        service, home, old, calls = self.make_service(clock=lambda: now[0], timeout=2)
        first = service.start()['authorization_url']
        now[0] = 4.0
        self.assertEqual(service.status()['phase'], 'failed')
        second = service.start()['authorization_url']
        self.assertNotEqual(first, second)
        self.assertEqual((home / 'google_token.json').read_bytes(), old)
        self.assertEqual(self.callback(service)[0], 200)

    def test_concurrent_start_reuses_single_session(self):
        from concurrent.futures import ThreadPoolExecutor
        service, home, old, calls = self.make_service()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: service.start(), range(16)))
        self.assertEqual(len({r['authorization_url'] for r in results}), 1)
        self.assertEqual(service.status()['phase'], 'waiting')

    def test_host_origin_and_fetch_rejections_preserve_session(self):
        service, home, old, calls = self.make_service()
        for headers in ({'Host': 'evil.example'}, {'Origin': 'https://evil.example'}, {'Sec-Fetch-Mode': 'cors'}):
            self.assertEqual(self.callback(service, headers=headers)[0], 400)
            self.assertEqual(service.status()['phase'], 'waiting')
        self.assertEqual(calls, [])
        self.assertEqual((home / 'google_token.json').read_bytes(), old)

    def test_endpoint_substitution_and_client_mismatch_fail_closed(self):
        for field, value in [('auth_uri', 'http://accounts.google.com/o/oauth2/auth'),
                             ('token_uri', 'https://evil.example/token'),
                             ('token_uri', 'file:///TESTONLY'), ('client_id', 'TESTONLY-other')]:
            service, home, old, calls = self.make_service()
            path = home / 'google_client_secret.json'
            config = json.loads(path.read_text())
            config['installed'][field] = value
            path.write_text(json.dumps(config))
            self.assertEqual(service.start()['phase'], 'failed')
            self.assertIsNone(service._session)
            self.assertEqual((home / 'google_token.json').read_bytes(), old)

    def test_verifying_start_does_not_replace_session_and_close_prevents_commit(self):
        import threading
        entered, release = threading.Event(), threading.Event()
        def verify(creds):
            entered.set()
            release.wait(4)
            return True
        service, home, old, calls = self.make_service(verifier=verify)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.callback, service)
            self.assertTrue(entered.wait(2))
            self.assertEqual(service.start()['phase'], 'verifying')
            self.assertNotIn('authorization_url', service.start())
            # Signal cancellation without waiting on the blocked verifier.
            closer = threading.Thread(target=service.close)
            closer.start()
            release.set()
            closer.join(4)
            self.assertEqual(pending.result()[0], 400)
        self.assertEqual((home / 'google_token.json').read_bytes(), old)

    def test_success_replay_cannot_exchange_twice(self):
        import http.client
        from urllib.parse import parse_qs, urlsplit, urlencode
        service, home, old, calls = self.make_service()
        query = parse_qs(urlsplit(service.start()['authorization_url']).query)
        redirect = urlsplit(query['redirect_uri'][0])
        self.assertEqual(self.callback(service)[0], 200)
        service._thread.join(2)
        connection = http.client.HTTPConnection('127.0.0.1', redirect.port, timeout=.5)
        try:
            with self.assertRaises(OSError):
                connection.request('GET', redirect.path + '?' + urlencode({'state': query['state'][0], 'code': 'TESTONLY-code'}))
                connection.getresponse()
        finally:
            connection.close()
        self.assertEqual(calls, ['TESTONLY-code'])

    def test_connected_status_invalidates_when_shared_token_changes(self):
        service, home, old, calls = self.make_service()
        self.assertEqual(self.callback(service)[0], 200)
        (home / 'google_token.json').write_bytes(old)
        self.assertFalse(service.status()['connected'])

    def test_scope_expansion_missing_refresh_and_reduced_grants_are_rejected(self):
        for mutation in (lambda creds: setattr(creds, 'refresh_token', None),
                         lambda creds: setattr(creds, 'granted_scopes', ['https://www.googleapis.com/auth/drive']),
                         lambda creds: setattr(creds, 'granted_scopes', ['https://www.googleapis.com/auth/spreadsheets', 'TESTONLY-extra'])):
            service, home, old, calls = self.make_service()
            original = service.flow_factory
            def factory(*args, **kwargs):
                flow = original(*args, **kwargs)
                fetch = flow.fetch_token
                def changed(**kwargs):
                    fetch(**kwargs)
                    mutation(flow.credentials)
                flow.fetch_token = changed
                return flow
            service.flow_factory = factory
            self.assertEqual(self.callback(service)[0], 400)
            self.assertEqual((home / 'google_token.json').read_bytes(), old)

    def test_atomic_replace_failure_retains_old_token_and_removes_temporary(self):
        from unittest.mock import patch
        service, home, old, calls = self.make_service()
        with patch('google_auth_ui.os.replace', side_effect=OSError('TESTONLY-sensitive')):
            self.assertEqual(self.callback(service)[0], 400)
        self.assertEqual((home / 'google_token.json').read_bytes(), old)
        self.assertFalse(list(home.glob('*.tmp')))

    def test_existing_broad_scopes_are_preserved_without_expansion(self):
        from urllib.parse import urlsplit, parse_qs
        service, home, old, calls = self.make_service()
        path = home / 'google_token.json'
        token = json.loads(old)
        token['scopes'].append('https://www.googleapis.com/auth/drive.readonly')
        path.write_text(json.dumps(token))
        result = service.start()
        self.assertEqual(parse_qs(urlsplit(result['authorization_url']).query)['scope'][0].split(), token['scopes'])
        # Do not commit in this test: fake backup fixture intentionally protects original old bytes.

    def test_transport_uses_pinned_tls_endpoint_pkce_and_bounded_timeout(self):
        from google_auth_ui import _GoogleFlow, _challenge, TOKEN_URI
        from unittest.mock import patch
        from contextlib import nullcontext
        from urllib.parse import parse_qs
        import io
        config = {'installed': {'client_id': 'TESTONLY-client', 'client_secret': 'TESTONLY-secret',
            'auth_uri': 'https://accounts.google.com/o/oauth2/auth'}}
        flow = _GoogleFlow(config, scopes=['https://www.googleapis.com/auth/spreadsheets'], code_verifier='v' * 64)
        flow.redirect_uri = 'http://127.0.0.1:12345/TESTONLY'
        captured = []
        class Opener:
            def open(self, request, timeout):
                captured.append((request, timeout))
                return io.BytesIO(json.dumps({'access_token': 'TESTONLY-access', 'refresh_token': 'TESTONLY-refresh',
                    'token_type': 'Bearer', 'scope': 'https://www.googleapis.com/auth/spreadsheets', 'expires_in': 3600}).encode())
        with patch('urllib.request.build_opener', return_value=Opener()), patch('google_auth_ui._dns_guard', return_value=nullcontext()):
            flow.fetch_token(code='TESTONLY-code', timeout=15)
        request, timeout = captured[0]
        self.assertEqual(request.full_url, TOKEN_URI)
        self.assertEqual(timeout, 15)
        body = parse_qs(request.data.decode())
        self.assertEqual(body['code_verifier'], ['v' * 64])
        self.assertEqual(body['redirect_uri'], [flow.redirect_uri])
        self.assertEqual(flow.credentials.refresh_token, 'TESTONLY-refresh')

    def test_callback_clears_secret_query_with_csp_pinned_script(self):
        service, home, old, calls = self.make_service()
        status, headers, body = self.callback(service)
        self.assertIn('history.replaceState', body)
        self.assertIn('window.close()', body)
        self.assertIn("script-src 'sha256-", headers['Content-Security-Policy'])
        self.assertNotIn('TESTONLY', body)

    def test_timeout_during_verification_preserves_old_token(self):
        now = [0.0]
        def verify(creds):
            now[0] = 20.0
            return True
        service, home, old, calls = self.make_service(clock=lambda: now[0], timeout=10, verifier=verify)
        self.assertEqual(self.callback(service)[0], 400)
        self.assertEqual((home / 'google_token.json').read_bytes(), old)

    def test_missing_client_is_actionable_and_status_has_no_session(self):
        from google_auth_ui import GoogleAuthService
        with tempfile.TemporaryDirectory() as directory:
            service = GoogleAuthService(home=directory)
            self.addCleanup(service.close)
            self.assertEqual(service.status()['phase'], 'client_missing')
            self.assertEqual(set(service.status()), {'phase', 'message', 'connected'})
            self.assertNotIn('authorization_url', service.start())


if __name__ == '__main__':
    unittest.main()
