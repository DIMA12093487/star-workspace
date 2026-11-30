import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS
import importlib
from account_registry import AccountRegistry
from test_lead_email_reader import CONFIG, Mail

class Service:
    def __init__(self): self._lock=threading.RLock(); self._proc=None
    def status(self): return {'phase':'disconnected','method':'manual'}
    def avatar(self): return None

class ProviderTests(unittest.TestCase):
    def test_verified_email_conflict_rejected_before_transport(self):
        mod=importlib.import_module('lead_provider_readers')
        class Connected(Service):
            def status(self): return dict(phase='connected',method='manual',identity_verified=True,email='different@example.com')
        with tempfile.TemporaryDirectory() as root:
            registry=AccountRegistry(root,factory=lambda *a:Connected(),include_legacy=False)
            account=registry.create('email')['id'];mail=Mail()
            with patch('account_credentials.CredentialStore.load',return_value=dict(CONFIG)):
                reader=mod.LeadProviderReaders(registry,imap_factory=lambda *a,**kw:mail)
                with self.assertRaisesRegex(mod.ProviderReadError,'binding_identity_changed'):
                    reader.resolve('email',account,'client@example.com')
            self.assertEqual(mail.calls,[])

    def test_registry_slot_stdin_and_reverified_binding(self):
        mod=importlib.import_module('lead_provider_readers')
        with tempfile.TemporaryDirectory() as root:
            registry=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
            account=registry.create('telegram')['id']; slot=Path(root)/'telegram'/account
            slot.mkdir(parents=True,exist_ok=True); (slot/'panel.session').write_bytes(b'fixture')
            calls=[]
            def run(command,**kw):
                calls.append((command,kw)); payload=json.loads(kw['input'])
                result=dict(peer_id='telegram:7:user:8',self_id='7',endpoint='https://t.me/client_name')
                if payload['action']=='read': result.update(messages=[],coverage={'complete':False})
                return NS(returncode=0,stdout=json.dumps(result))
            reader=mod.LeadProviderReaders(registry,runner=run)
            binding=reader.resolve('telegram',account,'@Client_Name')
            self.assertEqual(binding['endpoint'],'@Client_Name')
            result=reader.read(binding)
            self.assertEqual(result['messages'],[])
            self.assertEqual(binding['account_id'],account)
            self.assertEqual(json.loads(calls[0][1]['input'])['session_dir'],str(slot))
            self.assertNotIn(str(slot),' '.join(calls[0][0]))
            self.assertEqual(calls[0][1]['timeout'],45)
            self.assertIn('-I',calls[0][0])

    def test_manual_email_resolve_does_not_select_mailbox(self):
        mod=importlib.import_module('lead_provider_readers')
        with tempfile.TemporaryDirectory() as root:
            registry=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
            account=registry.create('email')['id']; mail=Mail()
            with patch('account_credentials.CredentialStore.load',return_value=dict(CONFIG)):
                reader=mod.LeadProviderReaders(registry,imap_factory=lambda *a,**kw:mail)
                binding=reader.resolve('email',account,'client@example.com')
            self.assertEqual(binding['peer_id'],'email:owner@example.com:client@example.com')
            self.assertEqual(mail.calls,[('login',),('logout',)])

if __name__=='__main__': unittest.main()
