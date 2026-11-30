"""Offline own-test adapters: temporary registry only, never provider access."""
import asyncio
from contextlib import contextmanager
import importlib
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

APPROVED={'telegram':'https://t.me/repustar','email':'repustar@yandex.com'}
IDENT='a'*32

class Registry:
    from account_registry import AccountRegistry
    _validate=staticmethod(AccountRegistry._validate)
    def __init__(self,root):
        self.root=Path(root); self._lock=threading.RLock()
        self.state=dict(phase='connected',identity_verified=True,user_id=123,method='manual',email='repustar@yandex.com')
        self.backend=NS(_lock=threading.RLock(),_proc=None,_manual=NS(_lock=threading.RLock(),_thread=None))
        self.backend.status=lambda:dict(self.state)
        self.deleted=False
    def service(self,provider,ident):
        if ident!=IDENT or self.deleted: raise KeyError(ident)
        return self.backend

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.registry=Registry(self.temp.name)
    def adapter(self):
        module=importlib.import_module('own_test_tg_email')
        return module.TelegramEmailTestAdapters(self.registry,APPROVED)
    def file(self,channel,name):
        path=self.registry.root/channel/IDENT/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(b'OFFLINE DUMMY')
    def test_real_registry_tombstone_busy_and_invalid_text_are_passive(self):
        from account_registry import AccountRegistry
        root=Path(self.temp.name)/'registry'
        root.mkdir()
        (root/'accounts.json').write_text(json.dumps([dict(provider='telegram',id=IDENT,label='')]),encoding='utf-8')
        registry=AccountRegistry(root,factory=lambda *args:self.registry.backend,include_legacy=False)
        adapter=importlib.import_module('own_test_tg_email').TelegramEmailTestAdapters(registry,APPROVED)
        path=root/'telegram'/IDENT/'panel.session'; path.parent.mkdir(parents=True); path.write_bytes(b'DUMMY')
        self.assertTrue(adapter.available('telegram',IDENT)['ready'])
        self.registry.state['phase']='qr_ready'
        self.assertEqual(adapter.available('telegram',IDENT)['reason'],'account_busy')
        with patch('subprocess.run',side_effect=AssertionError('spawn')):
            for text in ('','   ',None,'x'*4097,'bad\x00'):
                with self.assertRaises(ValueError): adapter.send('telegram',IDENT,APPROVED['telegram'],text)
        registry._rows[0]['deleted']=True
        self.assertFalse(adapter.available('telegram',IDENT)['ready'])

    def test_passive_readiness_waits_bounded_for_snapshot_lock(self):
        self.file('telegram','panel.session')
        held=threading.Event()
        def snapshot():
            import time
            with self.registry._lock:
                held.set();time.sleep(0.12)
        thread=threading.Thread(target=snapshot);thread.start();self.addCleanup(thread.join)
        self.assertTrue(held.wait(1))
        with patch('socket.create_connection',side_effect=AssertionError('network')):
            self.assertTrue(self.adapter().available('telegram',IDENT)['ready'])

    def test_passive_availability_and_exact_allowlist(self):
        adapter=self.adapter()
        with patch('account_credentials.CredentialStore.load',side_effect=AssertionError('decrypt')),patch('socket.create_connection',side_effect=AssertionError('network')):
            self.assertFalse(adapter.available('telegram',IDENT)['ready'])
            self.file('telegram','panel.session')
            self.assertEqual(adapter.available('telegram',IDENT),dict(ready=True,reason='ready'))
            self.file('email','credentials.dpapi')
            self.assertTrue(adapter.available('email',IDENT)['ready'])
            self.registry.state['method']='oauth'
            self.assertEqual(adapter.available('email',IDENT)['reason'],'manual_mailbox_credentials_required')
            self.registry.deleted=True
            self.assertFalse(adapter.available('telegram',IDENT)['ready'])
        for channel,endpoint in [('whatsapp','x'),('telegram','@repustar'),('email','REPustar@yandex.com'),('telegram','C:/session')]:
            with self.assertRaises(ValueError): adapter.send(channel,IDENT,endpoint,'hello')
        self.assertFalse(adapter.available('telegram','C:/session')['ready'])

class RestoredTests(AdapterTests):
    def restore(self,channel):
        self.registry.state=dict(phase='disconnected',identity_verified=False,method='manual')
        self.receipt=dict(user_id=123,email=APPROVED['email'],last_verified=100,last_observed=101,session_saved=True)
        self.registry._cache=lambda provider,ident:NS(record=self.receipt)
        self.file(channel,'panel.session' if channel=='telegram' else 'credentials.dpapi')

    def test_restored_telegram_is_expected_identity_not_fresh_proof(self):
        self.restore('telegram'); adapter=self.adapter()
        before=dict(self.registry.state); receipt=dict(self.receipt)
        with patch('subprocess.run',side_effect=AssertionError('spawn')),patch('socket.create_connection',side_effect=AssertionError('network')),patch('account_cache.OwnProfileCache.decorate',side_effect=AssertionError('decorate')):
            self.assertEqual(adapter.available('telegram',IDENT),dict(ready=True,reason='ready'))
            with adapter._account('telegram',IDENT) as (_,expected):
                self.assertEqual(expected['user_id'],123)
                self.assertIs(expected['identity_verified'],False)
                self.assertEqual(expected['phase'],'disconnected')
        self.assertEqual(self.registry.state,before)
        self.assertEqual(self.receipt,receipt)

    def test_restored_email_keeps_expected_identity_without_decrypting(self):
        self.restore('email'); adapter=self.adapter()
        before=dict(self.registry.state); receipt=dict(self.receipt)
        with patch('account_credentials.CredentialStore.load',side_effect=AssertionError('decrypt')),patch('socket.create_connection',side_effect=AssertionError('network')):
            self.assertEqual(adapter.available('email',IDENT),dict(ready=True,reason='ready'))
            with adapter._account('email',IDENT) as (_,expected):
                self.assertEqual(expected.get('_expected_email'),APPROVED['email'])
                self.assertIs(expected['identity_verified'],False)
                self.assertEqual(expected['phase'],'disconnected')
        self.assertEqual(self.registry.state,before)
        self.assertEqual(self.receipt,receipt)
        config=dict(email=APPROVED['email'],password='OFFLINE',imap_host='imap.example.org',imap_port=993,smtp_host='smtp.example.org',smtp_port=465)
        events=[]
        class SMTP:
            def __init__(self,*args,**kw): events.append('connect')
            def ehlo(self): pass
            def login(self,email,password): events.append(('login',email))
            def send_message(self,*args,**kw): events.append('send'); return {}
            def close(self): events.append('close')
        with patch('account_credentials.CredentialStore.load',return_value=config),patch('account_email_transport.PinnedSMTPSSL',SMTP):
            self.assertEqual(adapter.send('email',IDENT,APPROVED['email'],'offline',subject='TESTONLY subject')['status'],'accepted')
        self.assertEqual(events,['connect',('login',APPROVED['email']),'send','close'])
        self.assertEqual(config,{})

    def test_restoration_rejects_missing_wrong_receipts_and_unsaved_accounts(self):
        for channel in ('telegram','email'):
            self.restore(channel); adapter=self.adapter(); good=dict(self.receipt)
            field='user_id' if channel=='telegram' else 'email'
            invalid=[None,True,0,-1,'123'] if channel=='telegram' else [None,'','not-email','bad\n@example.org']
            for key in ('last_verified','last_observed',field):
                values=invalid if key==field else [None,True,0,-1,'100',float('nan'),float('inf')]
                for value in values:
                    with self.subTest(channel=channel,key=key,value=value):
                        self.receipt.clear(); self.receipt.update(good)
                        if value is None: self.receipt.pop(key,None)
                        else: self.receipt[key]=value
                        self.assertEqual(adapter.available(channel,IDENT),dict(ready=False,reason='saved_sender_identity_required'))
            self.receipt.clear(); self.receipt.update(good)
            self.registry.state[field]=999 if channel=='telegram' else 'other@example.org'
            self.assertFalse(adapter.available(channel,IDENT)['ready'])
            self.registry.state.pop(field)
            self.receipt.clear()
            self.assertFalse(adapter.available(channel,IDENT)['ready'])
            self.receipt.update(good)
            name='panel.session' if channel=='telegram' else 'credentials.dpapi'
            (self.registry.root/channel/IDENT/name).unlink()
            self.assertFalse(adapter.available(channel,IDENT)['ready'])

    def test_restoration_never_overrides_busy_auth_or_error_phases(self):
        for channel in ('telegram','email'):
            self.restore(channel); adapter=self.adapter()
            for phase in ('starting','checking','qr_ready','password_required','browser_open','authorizing','waiting','verifying'):
                self.registry.state['phase']=phase
                with self.subTest(channel=channel,phase=phase):
                    self.assertEqual(adapter.available(channel,IDENT),dict(ready=False,reason='account_busy'))
            for phase in ('error','expired','failed','cancelled',None):
                self.registry.state['phase']=phase
                self.assertFalse(adapter.available(channel,IDENT)['ready'])
            self.registry.state['phase']='connected'
            self.assertFalse(adapter.available(channel,IDENT)['ready'])
            self.registry.state['phase']='disconnected'
            for owner in (self.registry.backend,self.registry.backend._manual):
                owner._thread=NS(is_alive=lambda:True)
                self.assertEqual(adapter.available(channel,IDENT),dict(ready=False,reason='account_busy'))
                owner._thread=None
            self.registry.backend._oauth=NS(_lock=threading.RLock(),_thread=NS(is_alive=lambda:True))
            self.assertEqual(adapter.available(channel,IDENT),dict(ready=False,reason='account_busy'))
            self.registry.backend._oauth._thread=None
            self.registry.backend._proc=NS(poll=lambda:None)
            self.assertEqual(adapter.available(channel,IDENT),dict(ready=False,reason='account_busy'))
            self.registry.backend._proc=None
            if channel=='email':
                self.registry.state['method']='oauth'
                self.assertEqual(adapter.available(channel,IDENT),dict(ready=False,reason='manual_mailbox_credentials_required'))

    def test_real_registry_reloads_receipts_with_disconnected_connectors_passively(self):
        from account_registry import AccountRegistry
        from account_telegram import AccountTelegram
        from account_email_connection import EmailConnectionConnector
        root=self.registry.root
        (root/'accounts.json').write_text(json.dumps([dict(provider=c,id=IDENT,label='') for c in ('telegram','email')]),encoding='utf-8')
        for channel in ('telegram','email'):
            self.restore(channel)
            (root/channel/IDENT/'own-profile.json').write_text(json.dumps(self.receipt),encoding='utf-8')
        receipts={c:(root/c/IDENT/'own-profile.json').read_bytes() for c in ('telegram','email')}
        def factory(channel,ident,path):
            if channel=='telegram': return AccountTelegram(session_dir=path)
            # Avoid even reading real OAuth client configuration in this test.
            oauth=NS(_lock=threading.RLock(),_thread=None,status=lambda:dict(phase='disconnected',oauth_providers=[]))
            return EmailConnectionConnector(path,oauth=oauth)
        with patch('account_credentials.CredentialStore.load',side_effect=AssertionError('decrypt')),patch('socket.create_connection',side_effect=AssertionError('network')),patch('subprocess.Popen',side_effect=AssertionError('worker')),patch('account_cache.atomic_write',side_effect=AssertionError('cache write')),patch('account_cache.OwnProfileCache.decorate',side_effect=AssertionError('decorate')):
            for _ in range(2):
                registry=AccountRegistry(root,factory=factory,include_legacy=False)
                adapter=importlib.import_module('own_test_tg_email').TelegramEmailTestAdapters(registry,APPROVED)
                for channel in ('telegram','email'):
                    state=registry.service(channel,IDENT).status()
                    self.assertEqual(state['phase'],'disconnected')
                    self.assertIs(state['identity_verified'],False)
                    self.assertEqual(adapter.available(channel,IDENT),dict(ready=True,reason='ready'))
                    self.assertEqual(registry.service(channel,IDENT).status(),state)
                    self.assertEqual((root/channel/IDENT/'own-profile.json').read_bytes(),receipts[channel])

    def test_restored_email_mismatch_and_login_failure_never_send(self):
        self.restore('email'); adapter=self.adapter()
        base=dict(email=APPROVED['email'],password='OFFLINE',imap_host='imap.example.org',imap_port=993,smtp_host='smtp.example.org',smtp_port=465)
        for address in ('other@example.org','Repustar@yandex.com'):
            config=dict(base,email=address)
            with patch('account_credentials.CredentialStore.load',return_value=config),patch('account_email_transport.PinnedSMTPSSL',side_effect=AssertionError('must reject before provider')) as smtp:
                with self.assertRaisesRegex(ValueError,'saved_sender_identity_required'):
                    adapter.send('email',IDENT,APPROVED['email'],'offline',subject='TESTONLY subject')
            smtp.assert_not_called(); self.assertEqual(config,{})
        events=[]
        class SMTP:
            def __init__(self,*args,**kw): pass
            def ehlo(self): pass
            def login(self,*args): events.append('login'); raise RuntimeError('OFFLINE')
            def send_message(self,*args,**kw): raise AssertionError('send after failed login')
            def close(self): events.append('close')
        config=dict(base)
        with patch('account_credentials.CredentialStore.load',return_value=config),patch('account_email_transport.PinnedSMTPSSL',SMTP):
            with self.assertRaisesRegex(ValueError,'provider_send_failed'):
                adapter.send('email',IDENT,APPROVED['email'],'offline',subject='TESTONLY subject')
        self.assertEqual(events,['login','close']); self.assertEqual(config,{})

    def test_restored_telegram_passes_exact_expected_id_to_worker(self):
        self.restore('telegram'); adapter=self.adapter()
        def worker(command,**kw):
            self.assertEqual(json.loads(kw['input'])['expected_self_id'],123)
            return NS(returncode=0,stdout=json.dumps(dict(status='accepted',provider_message_id='71',self_id='999')))
        with patch('subprocess.run',worker):
            with self.assertRaisesRegex(ValueError,'telegram_send_failed'):
                adapter.send('telegram',IDENT,APPROVED['telegram'],'offline')

class EmailTests(AdapterTests):
    def test_unknown_smtp_result_is_not_acceptance_no_retry(self):
        adapter=self.adapter(); self.file('email','credentials.dpapi')
        config=dict(email=APPROVED['email'],password='OFFLINE',imap_host='imap.example.org',imap_port=993,smtp_host='smtp.example.org',smtp_port=465)
        attempts=[]; closed=[]
        class SMTP:
            def __init__(self,*args,**kw): pass
            def ehlo(self): pass
            def login(self,*args): pass
            def send_message(self,*args,**kw): attempts.append(1); return None
            def close(self): closed.append(1)
        with patch('account_credentials.CredentialStore.load',return_value=config),patch('account_email_transport.PinnedSMTPSSL',SMTP):
            with self.assertRaises(ValueError): adapter.send('email',IDENT,APPROVED['email'],'hello',subject='TESTONLY subject')
        self.assertEqual(attempts,[1]); self.assertEqual(closed,[1]); self.assertEqual(config,{})

    def test_email_tls_acceptance_single_attempt_and_cleanup(self):
        adapter=self.adapter(); self.file('email','credentials.dpapi')
        events=[]; messages=[]
        class SMTP:
            def __init__(self,*args,**kw): events.append(('connect',args,kw))
            def ehlo(self): events.append('ehlo')
            def starttls(self,**kw): events.append('tls')
            def login(self,*args): events.append('login')
            def send_message(self,message,**kw): messages.append((message,kw)); return {}
            def close(self): events.append('close')
        for port in (465,587):
            events.clear(); messages.clear()
            config=dict(email='repustar@yandex.com',password='OFFLINE',imap_host='imap.example.org',imap_port=993,smtp_host='smtp.example.org',smtp_port=port)
            with patch('account_credentials.CredentialStore.load',return_value=config),patch('account_email_transport.PinnedSMTPSSL',SMTP),patch('account_email_transport.PinnedSMTP',SMTP):
                result=adapter.send('email',IDENT,APPROVED['email'],'Привет',subject='TESTONLY subject')
            self.assertEqual(result['status'],'accepted'); self.assertEqual(len(messages),1)
            message,kw=messages[0]
            self.assertEqual(message['Subject'],'TESTONLY subject')
            self.assertEqual(message.get_content().strip(),'Привет')
            self.assertEqual(message['Message-ID'],result['provider_message_id'])
            self.assertEqual(kw,dict(from_addr=APPROVED['email'],to_addrs=[APPROVED['email']]))
            self.assertEqual(events[-1],'close'); self.assertEqual(config,{})
            if port==587: self.assertLess(events.index('tls'),events.index('login'))

class TelegramTests(AdapterTests):
    def test_worker_protocol_invalid_input_redacts_errors(self):
        import io
        worker=importlib.import_module('own_test_telegram_worker')
        output=io.StringIO()
        with patch('sys.stdin',io.StringIO('{"SECRET":"must not appear"}\n')),patch('sys.stdout',output),patch('logging.disable'):
            worker.main()
        self.assertEqual(json.loads(output.getvalue()),dict(error='telegram_send_failed'))
        self.assertNotIn('SECRET',output.getvalue())

    def test_subprocess_failures_are_sanitized_and_not_retried(self):
        import subprocess
        adapter=self.adapter(); self.file('telegram','panel.session')
        cases=[NS(returncode=0,stdout='{"status":"accepted","provider_message_id":"71","self_id":"999"}'),NS(returncode=0,stdout='{"error":"SECRET"}'),NS(returncode=1,stdout='SECRET')]
        for response in cases:
            with patch('subprocess.run',return_value=response) as runner:
                with self.assertRaises(ValueError) as error: adapter.send('telegram',IDENT,APPROVED['telegram'],'hello')
                self.assertNotIn('SECRET',str(error.exception)); self.assertEqual(runner.call_count,1)
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('SECRET',45)) as runner:
            with self.assertRaises(ValueError) as error: adapter.send('telegram',IDENT,APPROVED['telegram'],'hello')
            self.assertNotIn('SECRET',str(error.exception)); self.assertEqual(runner.call_count,1)

    def test_subprocess_isolated_fixed_slot_and_strict_result(self):
        adapter=self.adapter(); self.file('telegram','panel.session')
        calls=[]
        def runner(command,**kw):
            calls.append((command,kw))
            return NS(returncode=0,stdout=json.dumps(dict(status='accepted',provider_message_id='71',self_id='123')))
        with patch('subprocess.run',runner):
            self.assertEqual(adapter.send('telegram',IDENT,APPROVED['telegram'],'hello'),dict(status='accepted',provider_message_id='71'))
        command,kw=calls[0]
        self.assertEqual(command[1:3],['-I','-B'])
        self.assertTrue(command[-1].endswith('own_test_telegram_worker.py'))
        payload=json.loads(kw['input'])
        self.assertEqual(payload['expected_self_id'],123)
        self.assertEqual(payload['session_dir'],str(self.registry.root/'telegram'/IDENT))
        self.assertLessEqual(kw['timeout'],45)
        self.assertEqual(len(calls),1)

    def test_worker_one_resolve_one_send_identity_and_cleanup(self):
        worker=importlib.import_module('own_test_telegram_worker')
        class Request:
            def __init__(self,*args,**kwargs): self.args=args; self.__dict__.update(kwargs)
        class Resolve(Request): pass
        class Send(Request): pass
        class PeerUser:
            def __init__(self,ident): self.user_id=ident
        class ShortSent:
            id=71; out=True
        class UpdateID: pass
        class Client:
            def __init__(self): self.calls=[]; self.closed=False; self.disconnected=False; self.session=NS(close=lambda:setattr(self,'closed',True))
            async def connect(self): pass
            async def get_me(self): return NS(id=123,bot=False)
            async def disconnect(self): self.disconnected=True
            async def __call__(self,request):
                self.calls.append(request)
                if isinstance(request,Resolve): return NS(peer=PeerUser(456),users=[NS(id=456,username=request.args[0],access_hash=789,bot=False)])
                if isinstance(request,Send): return ShortSent()
                raise AssertionError('unexpected provider call')
        functions=NS(contacts=NS(ResolveUsernameRequest=Resolve),messages=NS(SendMessageRequest=Send))
        types=NS(PeerUser=PeerUser,InputPeerUser=Request,UpdateShortSentMessage=ShortSent,UpdateMessageID=UpdateID)
        payload=dict(endpoint=APPROVED['telegram'],text='hello',expected_self_id=123)
        with patch.dict('sys.modules',{'telethon':NS(functions=functions,types=types)}):
            client=Client(); result=asyncio.run(worker.run_send(client,payload))
            self.assertEqual(result,dict(status='accepted',provider_message_id='71',self_id='123'))
            self.assertEqual(len(client.calls),2)
            self.assertIsInstance(client.calls[1],Send)
            self.assertIs(type(client.calls[1].random_id),int)
            self.assertTrue(client.closed and client.disconnected)
            client=Client()
            with self.assertRaises(ValueError): asyncio.run(worker.run_send(client,dict(payload,expected_self_id=999)))
            self.assertEqual(client.calls,[]); self.assertTrue(client.closed)
            # Worker follows the parent's exact constructor-approved endpoint,
            # not a separately hardcoded or auto-discovered target.
            client=Client()
            asyncio.run(worker.run_send(client,dict(payload,endpoint='https://t.me/other_approved')))
            self.assertEqual(client.calls[0].args,('other_approved',))

if __name__=='__main__': unittest.main()
