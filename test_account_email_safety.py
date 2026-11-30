"""No network: DNS/socket/TLS fixtures and temporary DPAPI fixture files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

class MailSafetyTests(unittest.TestCase):
    def test_public_resolution_rejects_mixed_private_answers(self):
        import account_email_transport as transport
        with patch.object(transport.socket,'getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',993)),(2,1,6,'',('127.0.0.1',993))]):
            with self.assertRaises(ValueError): transport.public_address('imap.example.com',993)
        with patch.object(transport.socket,'getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',993))]):
            self.assertEqual(transport.public_address('imap.example.com',993),'8.8.8.8')

    def test_pinned_transport_uses_numeric_address_but_original_tls_name(self):
        import account_email_transport as transport
        raw=Mock(); tls=Mock(); tls.wrap_socket.return_value=Mock()
        with patch.object(transport,'public_address',return_value='8.8.8.8'), patch.object(transport.socket,'create_connection',return_value=raw) as connect:
            client=object.__new__(transport.PinnedIMAP)
            client.host='imap.example.com'; client.port=993; client.ssl_context=tls
            client._create_socket(8)
            connect.assert_called_once_with(('8.8.8.8',993),8)
            tls.wrap_socket.assert_called_once_with(raw,server_hostname='imap.example.com')
        from account_email import EmailConnector
        connector=EmailConnector()
        self.assertIs(connector._imap,transport.PinnedIMAP)
        self.assertIs(connector._smtp,transport.PinnedSMTP)
        self.assertIs(connector._smtp_ssl,transport.PinnedSMTPSSL)

    def test_dpapi_store_roundtrip_has_no_plaintext_and_is_slot_bound(self):
        from account_credentials import CredentialStore
        with tempfile.TemporaryDirectory() as root:
            store=CredentialStore(Path(root)/'one')
            store.save({'password':'TESTONLY-secret','email':'fixture@example.com'})
            self.assertEqual(store.load()['password'],'TESTONLY-secret')
            blob=(Path(root)/'one'/'credentials.dpapi').read_bytes()
            self.assertNotIn(b'TESTONLY',blob)
            other=Path(root)/'two'; other.mkdir()
            (other/'credentials.dpapi').write_bytes(blob)
            with self.assertRaises(ValueError): CredentialStore(other).load()
            store.forget()
            self.assertFalse(store.exists())

    def test_manual_remember_requires_opt_in_and_recheck_is_explicit(self):
        from account_email import EmailConnector
        from account_credentials import CredentialStore
        from test_account_email import CONFIG
        calls=[]
        class IMAP:
            def __init__(self,*a,**kw): calls.append('connect')
            def login(self,*a): return 'OK',[]
            def logout(self): pass
        class SMTP:
            def __init__(self,*a,**kw): pass
            def ehlo(self): pass
            def starttls(self,**kw): pass
            def login(self,*a): pass
            def quit(self): pass
        with tempfile.TemporaryDirectory() as root:
            store=CredentialStore(root)
            connector=EmailConnector(imap_factory=IMAP,smtp_factory=SMTP,credential_store=store)
            connector.start(dict(CONFIG,remember=True)); connector._thread.join(3)
            self.assertEqual(connector.status()['phase'],'connected')
            self.assertTrue(store.exists())
            restored=EmailConnector(imap_factory=IMAP,smtp_factory=SMTP,credential_store=store)
            self.assertTrue(restored.status()['configured'])
            self.assertEqual(restored.status()['phase'],'disconnected')
            self.assertEqual(len(calls),1)
            restored.recheck(); restored._thread.join(3)
            self.assertEqual(len(calls),2)
            self.assertEqual(restored.status()['phase'],'connected')
            self.assertNotIn(CONFIG['password'],repr(restored.__dict__))

    def test_facade_restores_manual_configuration_without_decrypting_or_connecting(self):
        from account_credentials import CredentialStore
        from account_email_connection import EmailConnectionConnector
        from test_account_email_connection import FakeConnector
        from test_account_email import CONFIG
        with tempfile.TemporaryDirectory() as root:
            CredentialStore(root).save(CONFIG)
            with patch.object(CredentialStore,'load',side_effect=AssertionError('passive read decrypted credentials')):
                facade=EmailConnectionConnector(root,oauth=FakeConnector('oauth',[]))
                self.assertEqual(facade.status()['method'],'manual')
                self.assertTrue(facade.status()['configured'])
                self.assertEqual(facade.status()['phase'],'disconnected')
                self.assertTrue(callable(getattr(facade,'recheck',None)))

    def test_failure_stage_is_sanitized_and_remember_failure_never_persists(self):
        from account_email import EmailConnector
        from account_credentials import CredentialStore
        from test_account_email import CONFIG
        class IMAP:
            def __init__(self,*a,**kw): pass
            def login(self,*a): raise RuntimeError('TESTONLY-private-details')
            def logout(self): pass
        with tempfile.TemporaryDirectory() as root:
            store=CredentialStore(root)
            service=EmailConnector(imap_factory=IMAP,credential_store=store)
            service.start(dict(CONFIG,remember=True)); service._thread.join(3)
            self.assertEqual(service.status().get('error_stage'),'imap_auth')
            self.assertNotIn('TESTONLY',str(service.status()))
            self.assertFalse(store.exists())

    def test_successful_explicit_do_not_remember_removes_previous_secret(self):
        from account_email import EmailConnector
        from account_credentials import CredentialStore
        from test_account_email import CONFIG
        class IMAP:
            def __init__(self,*a,**kw): pass
            def login(self,*a): return 'OK',[]
            def logout(self): pass
        class SMTP:
            def __init__(self,*a,**kw): pass
            def ehlo(self): pass
            def starttls(self,**kw): pass
            def login(self,*a): pass
            def quit(self): pass
        with tempfile.TemporaryDirectory() as root:
            store=CredentialStore(root); store.save(CONFIG)
            service=EmailConnector(imap_factory=IMAP,smtp_factory=SMTP,credential_store=store)
            service.start(dict(CONFIG,remember=False)); service._thread.join(3)
            self.assertFalse(store.exists())
            self.assertEqual(service.status()['phase'],'connected')
            self.assertGreater(service.status()['last_verified'],0)

    def test_dns_deadline_and_multicast_fail_closed(self):
        import threading
        import account_email_transport as transport
        release=threading.Event()
        with patch.object(transport.socket,'getaddrinfo',side_effect=lambda *a,**k:release.wait(1)):
            try:
                with self.assertRaises(TimeoutError): transport.public_address('imap.example.com',993,timeout=.01)
            finally: release.set()
        with patch.object(transport.socket,'getaddrinfo',return_value=[(2,1,6,'',('224.0.0.1',993))]):
            with self.assertRaises(ValueError): transport.public_address('imap.example.com',993)

    def test_mail_presets_contain_only_tls_connection_fields(self):
        from account_email import manual_presets
        presets=manual_presets()
        self.assertEqual(set(presets),{'google','yandex','mailru'})
        for config in presets.values():
            self.assertEqual(set(config),{'imap_host','smtp_host','imap_port','smtp_port'})
            self.assertEqual(config['imap_port'],993)
            self.assertEqual(config['smtp_port'],465)
        presets['google']['imap_host']='changed'
        self.assertEqual(manual_presets()['google']['imap_host'],'imap.gmail.com')

if __name__=='__main__': unittest.main()
