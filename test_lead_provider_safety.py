"""Offline safety regressions; only provider transports / DPAPI are replaced."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace as NS
from account_registry import AccountRegistry
from lead_provider_readers import LeadProviderReaders, ProviderReadError
from lead_email_reader import read_email
from test_lead_provider_readers import Service
from test_lead_email_reader import CONFIG,Mail

class ProviderSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.service=Service()
        self.registry=AccountRegistry(self.temp.name,factory=lambda *a:self.service,include_legacy=False)
        self.ident=self.registry.create('telegram')['id']
        slot=Path(self.temp.name)/'telegram'/self.ident; slot.mkdir(parents=True,exist_ok=True)
        (slot/'panel.session').write_bytes(b'fixture')

    def test_running_auth_blocks_read(self):
        self.service._proc=NS(poll=lambda:None); runner=Mock()
        with self.assertRaisesRegex(ProviderReadError,'account_busy'):
            LeadProviderReaders(self.registry,runner=runner).resolve('telegram',self.ident,'@client_name')
        runner.assert_not_called()

    def test_concurrent_slot_rejected(self):
        def run(*args,**kwargs):
            with self.assertRaisesRegex(ProviderReadError,'account_busy'):
                reader.resolve('telegram',self.ident,'@client_name')
            return NS(returncode=0,stdout=json.dumps(dict(endpoint='https://t.me/client_name',peer_id='telegram:7:user:8',self_id='7')))
        reader=LeadProviderReaders(self.registry,runner=run)
        reader.resolve('telegram',self.ident,'@client_name')

    def test_flood_wait_prevents_new_transport(self):
        runner=Mock(return_value=NS(returncode=0,stdout='{"error":"flood_wait","retry_after":60}'))
        reader=LeadProviderReaders(self.registry,runner=runner)
        for _ in range(2):
            with self.assertRaisesRegex(ProviderReadError,'flood_wait') as raised:
                reader.resolve('telegram',self.ident,'@client_name')
            self.assertGreater(raised.exception.retry_after,0)
        self.assertEqual(runner.call_count,1)

    def test_timeout_sanitized(self):
        import subprocess
        runner=Mock(side_effect=subprocess.TimeoutExpired('SECRET',45))
        with self.assertRaises(ProviderReadError) as raised:
            LeadProviderReaders(self.registry,runner=runner).resolve('telegram',self.ident,'@client_name')
        self.assertNotIn('SECRET',str(raised.exception))

    def test_email_changed_self_rejected_before_network(self):
        account=self.registry.create('email')['id']; transport=Mock()
        with patch('account_credentials.CredentialStore.load',return_value=dict(CONFIG)):
            with self.assertRaisesRegex(ProviderReadError,'binding_identity_changed'):
                LeadProviderReaders(self.registry,imap_factory=transport).read(dict(provider='email',account_id=account,endpoint='client@example.com',peer_id='email:other@example.com:client@example.com'))
        transport.assert_not_called()

    def test_oauth_identity_not_mailbox_authorization(self):
        account=self.registry.create('email')['id']; self.service.status=lambda:dict(phase='connected',method='oauth')
        with patch('account_credentials.CredentialStore.load') as load:
            with self.assertRaisesRegex(ProviderReadError,'manual_mailbox_credentials_required'):
                LeadProviderReaders(self.registry).resolve('email',account,'client@example.com')
        load.assert_not_called()

    def test_missing_dpapi_credentials_fail_closed(self):
        account=self.registry.create('email')['id']; transport=Mock()
        with self.assertRaises(ProviderReadError):
            LeadProviderReaders(self.registry,imap_factory=transport).resolve('email',account,'client@example.com')
        transport.assert_not_called()

    def test_oversize_message_never_fetches_body(self):
        mail=Mail(); uid=mail.uid
        def oversized(*args):
            status,data=uid(*args)
            if args[0]=='FETCH' and 'HEADER' in args[2]:
                data=[(data[0][0].replace(b'SIZE 250',b'SIZE 900000'),data[0][1])]
            return status,data
        mail.uid=oversized
        result=read_email(CONFIG,'client@example.com',imap_factory=lambda *a,**k:mail)
        self.assertEqual(result['messages'],[])
        self.assertFalse(any(c[0]=='FETCH' and 'HEADER' not in c[2] for c in mail.calls))

    def test_email_query_injection_rejected_before_network(self):
        factory=Mock()
        for endpoint in ['x@example.com" ALL','x@example.com\r\n','../credentials.dpapi']:
            with self.assertRaises(ValueError): read_email(CONFIG,endpoint,imap_factory=factory)
        factory.assert_not_called()

if __name__=='__main__': unittest.main()
