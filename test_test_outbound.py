"""Synthetic isolated allowlist acceptance; never opens a real account."""
import tempfile,unittest
from pathlib import Path
from mailing_campaigns import MailingCampaigns

class TestOwnOutbound(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.repo=MailingCampaigns(Path(self.tmp.name)/'mail.sqlite3')
        self.policy={'enabled':True,'lead_id':'own-test','provider':'manual','point_key':'manual:fixture','job_id':'manual:fixture','channels':{'whatsapp':'https://wa.me/79990000001','telegram':'https://t.me/fixture','email':'fixture@example.test'}}
        self.lead={'id':'own-test','provider':'manual','point_key':'manual:fixture','status':'new','facts':{'is_test':True,'whatsapp':['https://wa.me/79990000001'],'telegram':['https://t.me/fixture'],'emails':['fixture@example.test']},'occurrences':[{'job_id':'manual:fixture'}]}
        self.sent=[]
        owner=self
        class Adapters:
            def available(self,channel,account):return {'ready':account=='owned','reason':'Fixture ready'}
            def send(self,channel,account,endpoint,text,**kwargs):
                owner.sent.append((channel,account,endpoint,text))
                return {'status':'accepted','provider_message_id':'fixture-message-1'}
        from test_outbound import OwnTestOutbound
        self.service=OwnTestOutbound(self.repo,lambda:self.policy,lambda ident:self.lead,Adapters())
        self.body={'channel':'whatsapp','selection':[{'job_id':'manual:fixture','key':'manual:fixture'}],'account_ids':['owned'],'text':'TESTONLY synthetic offer'}
    def test_only_approved_own_recipient_can_start_and_retry_does_not_repeat(self):
        preview=self.service.preview(self.body)
        self.assertTrue(preview['outbound_allowed']);self.assertEqual(self.sent,[])
        payload={**self.body,'idempotency_key':'fixture-action-1'}
        result=self.service.start(payload)
        self.assertEqual(result['status'],'accepted')
        self.assertEqual(self.service.start(payload)['status'],'accepted')
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.sent[0][2],'https://wa.me/79990000001')

    def test_changed_or_mixed_recipient_never_sends(self):
        for change in (
            {'selection':self.body['selection']+[{'job_id':'real-job','key':'real-company'}]},
            {'selection':[{'job_id':'manual:fixture','key':'someone-else'}]},
            {'account_ids':['owned','second']},
            {'recipient':'https://wa.me/79990000002'},
        ):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.service.start({**self.body,**change,'idempotency_key':'denied-action'})
        self.assertEqual(self.sent,[])
    def test_changed_saved_contact_or_stop_flag_blocks(self):
        self.lead['facts']['whatsapp']=['https://wa.me/79990000002']
        with self.assertRaises(ValueError):self.service.preview(self.body)
        self.lead['facts']['whatsapp']=[self.policy['channels']['whatsapp']]
        for state in ('blocked','declined'):
            self.lead['status']=state
            with self.assertRaises(ValueError):self.service.start({**self.body,'idempotency_key':'denied'})
        self.assertEqual(self.sent,[])
    def test_provider_unknown_is_quarantined_no_retry_across_accounts(self):
        def ambiguous(*args):
            self.sent.append(args)
            raise TimeoutError('Synthetic timeout after possible submission')
        self.service.adapters.send=ambiguous
        payload={**self.body,'idempotency_key':'unknown-action'}
        self.assertEqual(self.service.start(payload)['status'],'unknown')
        self.assertEqual(self.service.start(payload)['status'],'unknown')
        self.assertEqual(self.service.start({**payload,'idempotency_key':'another-action'})['status'],'skipped')
        self.assertEqual(len(self.sent),1)
        self.assertFalse(self.service.preview(self.body)['outbound_allowed'])
    def test_distinct_channels_and_deliberate_accepted_repeats_allowed(self):
        for action in range(21):
            provider=('whatsapp','telegram','email')[action % 3]
            payload={**self.body,'channel':provider,'idempotency_key':'action-'+str(action),**({'subject':'TESTONLY subject'} if provider=='email' else {})}
            self.assertEqual(self.service.start(payload)['status'],'accepted')
            self.assertEqual(self.service.start(payload)['status'],'accepted')
        self.assertEqual(len(self.sent),21)
        self.assertTrue(self.service.preview(self.body)['outbound_allowed'])
    def test_policy_revocation_and_unavailable_adapter_deny(self):
        self.policy['enabled']=False
        with self.assertRaises(ValueError):self.service.start({**self.body,'idempotency_key':'denied'})
        self.policy['enabled']=True
        self.assertFalse(self.service.preview({**self.body,'account_ids':['missing']})['outbound_allowed'])
        self.assertEqual(self.sent,[])

    def test_http_scope_does_not_enable_global_accounts_or_other_companies(self):
        from mailing_campaign_http import MailingCampaignAPI
        accounts=lambda:[{'id':'owned','provider':'whatsapp','label':'TESTONLY','connected':True}]
        api=MailingCampaignAPI(self.repo,lambda job:None,account_choices=accounts,test_outbound=self.service)
        code,data=api.handle('GET','/api/mailings/accounts')
        self.assertEqual(code,200)
        self.assertFalse(data['items'][0]['outbound_allowed'])
        self.assertTrue(data['items'][0]['test_outbound_ready'])
        code,data=api.handle('POST','/api/mailings/preview',self.body)
        self.assertEqual(code,200);self.assertTrue(data['outbound_allowed'])
        mixed={**self.body,'selection':self.body['selection']+[{'job_id':'real','key':'other'}]}
        code,data=api.handle('POST','/api/mailings/campaigns',{**mixed,'idempotency_key':'mixed'})
        self.assertEqual(code,409);self.assertFalse(data['outbound_allowed'])
        self.assertEqual(self.sent,[])
        code,data=api.handle('POST','/api/mailings/campaigns',{**self.body,'idempotency_key':'explicit-click'})
        self.assertEqual(code,200);self.assertEqual(data['status'],'accepted')
        self.assertEqual(len(self.sent),1)

    def test_parallel_clicks_claim_exactly_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier=Barrier(2)
        def action(_):
            barrier.wait(timeout=5)
            return self.service.start({**self.body,'idempotency_key':'parallel-click'})
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(action,range(2)))
        self.assertEqual(len(self.sent),1)
        self.assertTrue(all(result['status'] in {'accepted','unknown'} for result in results))
        self.assertEqual(self.service.start({**self.body,'idempotency_key':'parallel-click'})['status'],'accepted')

    def test_policy_loader_fails_closed_and_wrong_account_never_opens_registry(self):
        import json
        from own_test_sender import load_policy,OwnTestAdapters
        file=Path(self.tmp.name)/'policy.json'
        for raw in ('{}','[]','not JSON'):
            file.write_text(raw,encoding='utf-8');self.assertEqual(load_policy(file),{})
        policy={**self.policy,'account_ids':{c:['owned'] for c in self.policy['channels']}}
        file.write_text(json.dumps(policy),encoding='utf-8')
        self.assertEqual(load_policy(file),policy)
        adapter=OwnTestAdapters(lambda:self.fail('Registry must not be opened'),lambda:policy)
        self.assertFalse(adapter.available('whatsapp','other-account')['ready'])
        with self.assertRaises(ValueError):adapter.send('whatsapp','owned','https://wa.me/79990000002','Never send')

    def test_dispatcher_passes_only_telegram_and_email_endpoints(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from own_test_sender import OwnTestAdapters
        policy={**self.policy,'account_ids':{c:['owned'] for c in self.policy['channels']}}
        seen=[]
        class Adapter:
            def __init__(self,registry,endpoints):
                seen.append(endpoints)
                if set(endpoints)-{'telegram','email'}:raise ValueError('Unexpected channel')
            def available(self,channel,account_id):return {'ready':True}
        with patch.dict('sys.modules',{'own_test_tg_email':SimpleNamespace(TelegramEmailTestAdapters=Adapter)}):
            adapter=OwnTestAdapters(lambda:object(),lambda:policy)
            self.assertTrue(adapter.available('telegram','owned')['ready'])
            self.assertEqual(set(seen[0]),{'telegram','email'})

    def test_real_server_factory_keeps_test_scope_after_policy_reload(self):
        import json
        from types import SimpleNamespace
        import server
        root=Path(self.tmp.name)/'http-fixture'
        store=server.Store(root)
        policy={**self.policy,'account_ids':{c:['owned'] for c in self.policy['channels']}}
        (root/'own-test-outbound.json').write_text(json.dumps(policy),encoding='utf-8')
        manager=SimpleNamespace(store=store,google_maps_auth=SimpleNamespace(close=lambda:None))
        http=server.make_server(manager,0)
        try:
            http._lead_workspace_api=SimpleNamespace(repository=SimpleNamespace(get=lambda ident:self.lead))
            http.mailings_api.account_choices=lambda:[{'id':'owned','provider':'whatsapp','connected':False}]
            http.mailings_api.test_outbound.adapters=self.service.adapters
            code,data=http.mailings_api.handle('GET','/api/mailings/accounts')
            self.assertEqual(code,200);self.assertTrue(data['items'][0]['test_outbound_ready'])
            self.assertFalse(data['outbound_allowed'])
            self.assertEqual(http.mailings_api.handle('POST','/api/mailings/preview',self.body)[1]['outbound_allowed'],True)
            (root/'own-test-outbound.json').write_text('{}',encoding='utf-8')
            code,data=http.mailings_api.handle('POST','/api/mailings/campaigns',{**self.body,'idempotency_key':'revoked'})
            self.assertNotEqual(code,200);self.assertFalse(data.get('outbound_allowed',False))
            self.assertEqual(self.sent,[])
        finally:http.server_close();store.close()

    def test_accepted_provider_receipt_is_durable_without_delivery_claim(self):
        import json
        result=self.service.start({**self.body,'idempotency_key':'receipt'})
        with self.repo.connection() as db:
            stored=json.loads(db.execute('SELECT data FROM mailing_test_claims WHERE campaign_id=?',(result['id'],)).fetchone()[0])
            self.assertEqual(db.execute('SELECT count(*) FROM mailing_claims').fetchone()[0],0)
        self.assertEqual(stored['provider_message_id'],'fixture-message-1')
        self.assertEqual(stored['status'],'accepted')
        self.assertNotIn('delivered',stored);self.assertNotIn('claim_token',stored)

if __name__=='__main__':unittest.main()
