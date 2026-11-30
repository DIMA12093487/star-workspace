"""TESTONLY loopback HTTP boundary for mailing APIs; no providers/runtime data."""
import json
import threading
import unittest
from http.client import HTTPConnection
from types import SimpleNamespace
import server


class MailingRoutes(unittest.TestCase):
    def setUp(self):
        self.calls = []
        calls = self.calls
        class API:
            def handle(self, method, path, body=None):
                calls.append((method, path, body))
                return 200, {'items': [], 'outbound_allowed': False}
        self.http = server.LocalServer(('127.0.0.1', 0), server.Handler)
        self.http.manager = SimpleNamespace(store=SimpleNamespace(), google_maps_auth=SimpleNamespace(close=lambda: None))
        self.http._mailings_api = API()
        self.http.crm = SimpleNamespace(dispatch=lambda handler, write: False)
        self.thread = threading.Thread(target=self.http.serve_forever)
        self.thread.start()
        self.addCleanup(self.close)
        self.origin = 'http://127.0.0.1:' + str(self.http.server_port)

    def close(self):
        self.http.shutdown()
        self.thread.join(5)
        self.http.server_close()

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
        try:
            connection.request(method, path, body=None if body is None else json.dumps(body), headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read()), dict(response.getheaders())
        finally:
            connection.close()

    def test_passive_get_forwards_query_without_payload(self):
        path = '/api/mailings/templates?channel=telegram'
        status, data, headers = self.request('GET', path)
        self.assertEqual(status, 200)
        self.assertEqual(self.calls, [('GET', path, None)])
        self.assertFalse(data['outbound_allowed'])
        self.assertEqual(headers['Cache-Control'], 'no-store')

    def test_post_requires_panel_origin_and_forwards_literal_text(self):
        body = {'channel': 'email', 'name': 'TESTONLY', 'text': 'АБВ\n<script>x</script>'}
        headers = {'Origin': self.origin, 'X-Repustar-Request': '1', 'Content-Type': 'application/json', 'Sec-Fetch-Site': 'same-origin'}
        status, _, _ = self.request('POST', '/api/mailings/templates', body, headers)
        self.assertEqual(status, 200)
        self.assertEqual(self.calls, [('POST', '/api/mailings/templates', body)])

    def test_foreign_origin_is_rejected_before_repository(self):
        headers = {'Origin': 'https://example.invalid', 'X-Repustar-Request': '1', 'Content-Type': 'application/json'}
        status, _, _ = self.request('POST', '/api/mailings/templates', {}, headers)
        self.assertEqual(status, 403)
        self.assertEqual(self.calls, [])

    def test_real_template_repository_mounted_on_server(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            store = server.Store(Path(folder))
            manager = SimpleNamespace(store=store, google_maps_auth=SimpleNamespace(close=lambda: None))
            application = server.make_server(manager, 0)
            try:
                api = application.mailings_api
                code, template = api.handle('POST', '/api/mailings/templates', {'channel': 'email', 'name': 'TESTONLY saved', 'text': 'TESTONLY literal text'})
                self.assertEqual(code, 200)
                code, listing = api.handle('GET', '/api/mailings/templates?channel=email')
                self.assertEqual(code, 200)
                self.assertEqual(listing['items'][0]['id'], template['id'])
                self.assertTrue((Path(folder) / 'mailings-v2.sqlite3').is_file())
            finally:
                application.server_close()
                store.close()

    def test_cross_site_get_never_reaches_repository(self):
        status, _, _ = self.request('GET', '/api/mailings/accounts', headers={'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(status, 403)
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
