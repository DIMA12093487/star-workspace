import unittest
from unittest.mock import Mock
import importlib

CONFIG=dict(email='owner@example.com',password='fixture-only',imap_host='imap.example.com',imap_port=993,smtp_host='smtp.example.com',smtp_port=465)
RAW=b'From: Client <client@example.com>\r\nTo: owner@example.com\r\nDate: Mon, 09 Nov 2026 01:00:00 +0000\r\nMessage-ID: <one@example.com>\r\nSubject: Hello\r\n\r\nSelected message'
class Mail:
    def __init__(self): self.calls=[]
    def list(self,*args): self.calls.append(('LIST',args)); return 'OK',[]
    def login(self,*args): self.calls.append(('login',)); return 'OK',[]
    def select(self,*args,**kw): self.calls.append(('select',args,kw)); return 'OK',[b'3']
    def response(self,key): return key,[b'42']
    def uid(self,*args):
        self.calls.append(args)
        if args[0]=='SEARCH': return 'OK',[b'1 2']
        if 'HEADER' in args[2]:
            raw=RAW if args[1]=='1' else RAW.replace(b'client@example.com',b'notclient@example.com')
            return 'OK',[(b'1 (UID '+args[1].encode()+b' RFC822.SIZE 250 BODY[HEADER] {200}',raw.split(b'\r\n\r\n')[0]+b'\r\n\r\n')]
        return 'OK',[(b'1 (UID 1 BODY[] {250}',RAW)]
    def logout(self): self.calls.append(('logout',))

class EmailTests(unittest.TestCase):
    def test_special_use_sent_readonly_exact_folder(self):
        mod=importlib.import_module('lead_email_reader')
        class SentMail(Mail):
            def list(self,*args):
                self.calls.append(('LIST',args)); return 'OK',[b'(\\Sent) "/" "Sent Items"',b'(\\Archive) "/" "Archive"']
            def select(self,*args,**kw):
                self.folder=args[0]; return super().select(*args,**kw)
            def uid(self,*args):
                if self.folder=='INBOX': return super().uid(*args)
                self.calls.append(args)
                if args[0]=='SEARCH': return 'OK',[b'9']
                raw=RAW.replace(b'From: Client <client@example.com>',b'From: owner@example.com').replace(b'To: owner@example.com',b'To: client@example.com').replace(b'<one@example.com>',b'<two@example.com>')
                return 'OK',[(b'1 (UID 9 RFC822.SIZE 250 BODY[] {250}',raw)]
        mail=SentMail(); result=mod.read_email(CONFIG,'client@example.com',imap_factory=lambda *a,**k:mail)
        self.assertEqual({m['direction'] for m in result['messages']},{'incoming','outgoing'})
        self.assertIn(('select',('"Sent Items"',),{'readonly':True}),mail.calls)
        self.assertFalse(result['coverage']['complete'])
        from message_threads import reply_state
        self.assertEqual(reply_state(result['messages'],result['coverage'])['freshness'],'partial')
        self.assertTrue(all('PEEK' in c[2] for c in mail.calls if c[0]=='FETCH'))

    def test_total_deadline_interrupts_transport(self):
        import threading
        from types import SimpleNamespace
        mod=importlib.import_module('lead_email_reader'); released=threading.Event()
        mail=Mail()
        mail.sock=SimpleNamespace(shutdown=lambda *a:released.set(),close=lambda:None)
        def login(*args):
            if not released.wait(1): raise AssertionError('Reader did not interrupt blocked transport')
            return 'OK',[]
        mail.login=login
        with self.assertRaisesRegex(ValueError,'Selected mailbox read unavailable'):
            mod.read_email(CONFIG,'client@example.com',imap_factory=lambda *a,**k:mail,attempt_timeout=0.02)
        self.assertTrue(released.is_set())

    def test_selected_address_peek_and_uid_namespace(self):
        mod=importlib.import_module('lead_email_reader')
        mail=Mail(); factory=Mock(return_value=mail)
        result=mod.read_email(CONFIG,'client@example.com',imap_factory=factory)
        self.assertEqual([m['id'] for m in result['messages']],['INBOX:42:1'])
        self.assertEqual(result['messages'][0]['text'],'Selected message')
        self.assertEqual(result['messages'][0]['message_id'],'<one@example.com>')
        self.assertEqual(result['messages'][0]['addresses'],['client@example.com','owner@example.com'])
        self.assertFalse(result['coverage']['complete'])
        self.assertIn(('select',('INBOX',),{'readonly':True}),mail.calls)
        self.assertEqual([c[1] for c in mail.calls if c[0]=='FETCH' and 'HEADER' not in c[2]],['1'])
        search=next(c for c in mail.calls if c[0]=='SEARCH')
        self.assertIn('FROM "client@example.com"',search[2]); self.assertIn('TO "owner@example.com"',search[2])
        self.assertTrue(factory.call_args.kwargs['ssl_context'].check_hostname)
        self.assertEqual(mail.calls[-1],('logout',))
        from message_threads import select_email_chain
        self.assertEqual(select_email_chain(result['messages'],'client@example.com','<one@example.com>','42'),result['messages'])

if __name__=='__main__': unittest.main()
