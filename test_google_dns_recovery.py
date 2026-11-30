"""TESTONLY: DNS failure at Google refresh; no tokens or external requests."""
import socket
import unittest
from unittest.mock import patch
import maps_reader as m

class GoogleDNSRecoveryTests(unittest.TestCase):
    def test_google_dns_failure_recovers_with_scoped_lookup_and_restores_resolver(self):
        self.assertTrue(callable(getattr(m.p, 'google_dns_guard', None)), 'scoped Google DNS guard missing')
        original = socket.getaddrinfo
        lookups = []
        def system(host, *args):
            if host == 'oauth2.googleapis.com':
                raise socket.gaierror(socket.EAI_AGAIN, 'TESTONLY DNS unavailable')
            return original(host, *args)
        def backup(host):
            lookups.append(host)
            return ['8.8.8.8']
        with patch.object(socket, 'getaddrinfo', system):
            with m.p.google_dns_guard(lookup=backup):
                for _ in range(2):
                    rows = socket.getaddrinfo('oauth2.googleapis.com',443,0,socket.SOCK_STREAM)
                    self.assertTrue(rows)
                    self.assertEqual(rows[0][4][0], '8.8.8.8')
            self.assertIs(socket.getaddrinfo, system)
        self.assertIs(socket.getaddrinfo, original)
        self.assertEqual(lookups, ['oauth2.googleapis.com'])

    def test_encrypted_lookup_is_bounded_and_uses_no_authentication_data(self):
        self.assertTrue(callable(getattr(m.p, '_google_doh_lookup', None)), 'encrypted DNS lookup missing')
        from types import SimpleNamespace
        import json
        answer={'Status':0,'Answer':[{'name':'oauth2.googleapis.com','type':1,'data':'8.8.4.4'}]}
        done=SimpleNamespace(returncode=0,stdout=json.dumps(answer).encode())
        with patch.object(m.p.subprocess,'run',return_value=done) as run:
            self.assertEqual(m.p._google_doh_lookup('oauth2.googleapis.com'),['8.8.4.4'])
            args=run.call_args.args[0]
            self.assertIn('cloudflare-dns.com:443:1.1.1.1',args)
            self.assertNotIn('-k',args)
            self.assertLessEqual(run.call_args.kwargs['timeout'],8)
            self.assertNotIn('Authorization',' '.join(args))
        with patch.object(m.p.subprocess,'run',return_value=SimpleNamespace(returncode=6,stdout=b'')):
            with self.assertRaises(socket.gaierror):m.p._google_doh_lookup('oauth2.googleapis.com')

    def test_native_google_readers_scope_refresh_dns_and_restore_on_error(self):
        import sys, types, google_base
        class ReachedRefresh(Exception): pass
        class FakeCredentials:
            valid=False
            @classmethod
            def from_authorized_user_file(cls, path):return cls()
            def refresh(self, request):
                socket.getaddrinfo('oauth2.googleapis.com',443,0,socket.SOCK_STREAM)
                raise ReachedRefresh('TESTONLY stop before token persistence')
        modules={name:types.ModuleType(name) for name in ('google','google.oauth2','google.oauth2.credentials','google.auth','google.auth.transport','google.auth.transport.requests')}
        modules['google.oauth2.credentials'].Credentials=FakeCredentials
        modules['google.auth.transport.requests'].Request=type('Request',(),{})
        original=socket.getaddrinfo
        def system(host,*args):
            if host=='oauth2.googleapis.com':raise socket.gaierror(socket.EAI_AGAIN,'TESTONLY DNS unavailable')
            return original(host,*args)
        for reader in (m.p.sheets_read_native,google_base.read_native):
            with self.subTest(reader=reader.__name__),patch.dict(sys.modules,modules),patch.object(socket,'getaddrinfo',system),patch.object(m.p,'_google_doh_lookup',return_value=['8.8.8.8']):
                with self.assertRaises(ReachedRefresh):reader()
                self.assertIs(socket.getaddrinfo,system)

if __name__ == '__main__':
    unittest.main()
