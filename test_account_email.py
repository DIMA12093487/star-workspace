"""AUTH-only email tests with injected transports, never real mail/network."""
import threading
import unittest
from unittest.mock import Mock

CONFIG = dict(email='owner@example.com', password='fixture-secret', imap_host='imap.example.com', imap_port=993, smtp_host='smtp.example.com', smtp_port=587)

class EmailTests(unittest.TestCase):
    def test_auth_only_tls_no_mail_access_and_no_secret_retention(self):
        import account_email
        calls=[]
        class IMAP:
            def __init__(self,*a,**kw): calls.append(('imap',a,kw))
            def login(self,*a): calls.append(('imap_login',a)); return 'OK', []
            def logout(self): calls.append(('logout',))
        class SMTP:
            def __init__(self,*a,**kw): calls.append(('smtp',a,kw))
            def ehlo(self): calls.append(('ehlo',))
            def starttls(self,**kw): calls.append(('tls',kw)); return 220,b'ok'
            def login(self,*a): calls.append(('smtp_login',a)); return 235,b'ok'
            def quit(self): calls.append(('quit',))
        connector=account_email.EmailConnector(imap_factory=IMAP,smtp_factory=SMTP)
        self.assertEqual(connector.status()['phase'],'disconnected')
        self.assertEqual(calls,[])
        connector.start(CONFIG)
        connector._thread.join(3)
        state=connector.status()
        self.assertEqual(state['phase'],'connected')
        self.assertEqual(state['email'],CONFIG['email'])
        self.assertTrue(state['identity_verified'])
        self.assertFalse(state['outbound_allowed'])
        names=[c[0] for c in calls]
        self.assertLess(names.index('tls'),names.index('smtp_login'))
        self.assertEqual([x for x in names if x in ('select','fetch','sendmail')],[])
        self.assertNotIn(CONFIG['password'],repr(connector.__dict__))
        self.assertEqual(connector.cancel()['phase'],'disconnected')

class EmailFailureTests(unittest.TestCase):
    def test_cancel_during_starttls_prevents_subsequent_auth(self):
        import account_email
        entered=threading.Event(); release=threading.Event(); calls=[]
        class IMAP:
            def __init__(self,*a,**kw): pass
            def login(self,*a): return 'OK',[]
            def logout(self): pass
        class SMTP:
            def __init__(self,*a,**kw): pass
            def ehlo(self): pass
            def starttls(self,**kw): entered.set(); release.wait(2)
            def login(self,*a): calls.append('AUTH')
            def quit(self): pass
        connector=account_email.EmailConnector(imap_factory=IMAP,smtp_factory=SMTP)
        connector.start(CONFIG)
        self.assertTrue(entered.wait(2))
        connector.cancel(); release.set(); connector._thread.join(3)
        self.assertEqual(calls,[])
        self.assertEqual(connector.status()['phase'],'disconnected')

    def test_overall_deadline_expires_and_invalidates_late_auth(self):
        import account_email
        entered=threading.Event(); release=threading.Event(); calls=[]
        class IMAP:
            def __init__(self,*a,**kw): pass
            def login(self,*a): entered.set(); release.wait(2); return 'OK',[]
            def logout(self): pass
        connector=account_email.EmailConnector(imap_factory=IMAP,smtp_factory=lambda *a,**k:calls.append('SMTP'),attempt_timeout=.03)
        connector.start(CONFIG)
        self.assertTrue(entered.wait(2))
        connector._timer.join(2)
        self.assertEqual(connector.status()['phase'],'expired')
        release.set(); connector._thread.join(3)
        self.assertEqual(connector.status()['phase'],'expired')
        self.assertEqual(calls,[])

    def test_implicit_tls_465_uses_verified_context_and_bounded_sockets(self):
        import account_email
        import ssl
        calls=[]
        class IMAP:
            def __init__(self,*a,**kw): calls.append(('imap',kw))
            def login(self,*a): return 'OK',[]
            def logout(self): pass
        class SMTP:
            def __init__(self,*a,**kw): calls.append(('smtp',kw))
            def ehlo(self): pass
            def login(self,*a): return 235,b'ok'
            def quit(self): pass
        connector=account_email.EmailConnector(imap_factory=IMAP,smtp_ssl_factory=SMTP)
        connector.start(dict(CONFIG,smtp_port=465)); connector._thread.join(3)
        self.assertEqual(connector.status()['phase'],'connected')
        for name,kwargs in calls:
            context=kwargs['ssl_context' if name=='imap' else 'context']
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
            self.assertEqual(kwargs['timeout'],8)

    def test_failed_auth_is_sanitized_and_does_not_reach_smtp(self):
        import account_email
        class IMAP:
            def __init__(self,*a,**kw): pass
            def login(self,*a): raise RuntimeError('fixture-secret-private-host')
            def logout(self): pass
        smtp=Mock(side_effect=AssertionError('must not reach SMTP'))
        connector=account_email.EmailConnector(imap_factory=IMAP,smtp_factory=smtp)
        connector.start(CONFIG); connector._thread.join(3)
        self.assertEqual(connector.status()['phase'],'error')
        self.assertNotIn('fixture-secret',str(connector.status()))
        smtp.assert_not_called()

    def test_invalid_configuration_never_starts_transport(self):
        import account_email
        factory=Mock(side_effect=AssertionError('no transport'))
        connector=account_email.EmailConnector(imap_factory=factory)
        for override in ({'imap_port':143},{'smtp_port':25},{'smtp_port':True},{'imap_host':'evil\r\nHOST'},{'smtp_host':'https://example.com'},{'email':'x\r\n@example.com'},{'password':''},{'path':'secret'}):
            with self.subTest(override=override), self.assertRaises(ValueError): connector.start(dict(CONFIG,**override))
        self.assertEqual(connector.status()['phase'],'disconnected')
        factory.assert_not_called()

if __name__ == '__main__': unittest.main()
