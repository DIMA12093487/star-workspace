import unittest
from datetime import datetime, timezone


class ReplyStateTest(unittest.TestCase):
    def test_coverage_is_required_for_negative_reply_claims(self):
        from message_threads import reply_state
        clock = datetime(2026,11,8,12,tzinfo=timezone.utc)
        outgoing = dict(id='1',direction='outgoing',timestamp='2026-11-08T10:00:00Z',text='TESTONLY')
        coverage = dict(complete=True,history_complete=True,since='2026-11-08T00:00:00Z',through='2026-11-08T12:00:00Z',checked_at='2026-11-08T12:00:00Z')
        self.assertEqual(reply_state([],{},clock)['state'],'not_checked')
        self.assertEqual(reply_state([outgoing],{},clock)['state'],'not_checked')
        self.assertEqual(reply_state([outgoing],coverage,clock)['state'],'waiting')
        self.assertEqual(reply_state([],coverage,clock)['state'],'not_contacted')
        incoming = dict(id='2',direction='incoming',timestamp='2026-11-08T11:00:00Z',text='TESTONLY answer')
        self.assertEqual(reply_state([outgoing,incoming],coverage,clock)['state'],'replied')
        self.assertEqual(reply_state([dict(outgoing,failed=True)],coverage,clock)['state'],'not_contacted')
        self.assertEqual(reply_state([outgoing],dict(coverage,error='unavailable'),clock)['state'],'not_checked')
        self.assertTrue(reply_state([outgoing],coverage,datetime(2026,11,9,tzinfo=timezone.utc))['stale'])
        self.assertEqual(reply_state([outgoing],dict(coverage,since='2026-11-08T11:00:00Z'),clock)['state'],'not_checked')

    def test_timestamp_tie_outside_id_window_does_not_prove_waiting(self):
        from message_threads import reply_state
        clock=datetime(2026,11,8,12,tzinfo=timezone.utc)
        coverage=dict(complete=True,since='2026-11-08T10:00:00Z',through='2026-11-08T12:00:00Z',checked_at='2026-11-08T12:00:00Z',
            reconcile=dict(kind='telegram_latest_ids',min_id=10,observed_ids=['10']))
        old=dict(id='9',direction='outgoing',timestamp='2026-11-08T10:00:00Z')
        self.assertEqual(reply_state([old],coverage,clock)['state'],'not_checked')

    def test_telegram_same_second_uses_numeric_provider_order(self):
        from message_threads import reply_state
        clock=datetime(2026,11,8,12,tzinfo=timezone.utc)
        coverage=dict(complete=True,since='2026-11-08T10:00:00Z',through='2026-11-08T12:00:00Z',checked_at='2026-11-08T12:00:00Z',
            reconcile=dict(kind='telegram_latest_ids',min_id=9,observed_ids=['9','10']))
        out=dict(id='9',direction='outgoing',timestamp='2026-11-08T10:00:00Z')
        inc=dict(out,id='10',direction='incoming')
        self.assertEqual(reply_state([out,inc],coverage,clock)['state'],'replied')
        self.assertEqual(reply_state([dict(out,id='10'),dict(inc,id='9')],coverage,clock)['state'],'waiting')

    def test_recent_empty_window_cannot_prove_no_prior_contact(self):
        from message_threads import reply_state
        clock=datetime(2026,11,8,12,tzinfo=timezone.utc)
        coverage=dict(complete=True,since='2026-11-08T00:00:00Z',through='2026-11-08T12:00:00Z',checked_at='2026-11-08T12:00:00Z')
        self.assertEqual(reply_state([],coverage,clock)['state'],'not_checked')
        self.assertEqual(reply_state([],dict(coverage,history_complete=True),clock)['state'],'not_contacted')

    def test_stale_positive_evidence_is_not_a_current_reply_claim(self):
        from message_threads import reply_state
        clock=datetime(2026,11,8,12,tzinfo=timezone.utc)
        incoming=dict(id='1',direction='incoming',timestamp='2026-11-08T10:00:00Z')
        coverage=dict(complete=True,since='2026-11-08T00:00:00Z',through='2026-11-08T10:00:00Z',checked_at='2026-11-08T12:00:00Z')
        result=reply_state([incoming],coverage,clock)
        self.assertEqual(result['state'],'not_checked')
        self.assertTrue(result['observed_reply'])
        self.assertEqual(result['freshness'],'stale')
        self.assertEqual(reply_state([incoming],dict(coverage,through='2026-11-08T12:00:00Z'),clock)['state'],'replied')
        result=reply_state([incoming],{},clock)
        self.assertTrue(result['observed_reply'])
        self.assertEqual(result['state'],'not_checked')

    def test_impossible_or_partial_coverage_never_means_waiting(self):
        from message_threads import reply_state
        clock=datetime(2026,11,8,12,tzinfo=timezone.utc)
        event=dict(id='1',direction='outgoing',timestamp='2026-11-08T10:00:00Z')
        coverage=dict(complete=True,since='2026-11-08T00:00:00Z',through='2026-11-08T13:00:00Z',checked_at='2026-11-08T13:00:00Z')
        self.assertEqual(reply_state([event],coverage,clock)['state'],'not_checked')
        self.assertEqual(reply_state([event],dict(coverage,complete=False),clock)['state'],'not_checked')

class ThreadStoreTest(unittest.TestCase):
    def test_latest_window_reconciles_deleted_outgoing_atomically(self):
        import tempfile
        from pathlib import Path
        from lead_workspace import LeadWorkspace
        from message_threads import ThreadStore
        from test_lead_workspace import job
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'test.sqlite3'); lead=repo.import_selected(job(),['org:1'])[0]
            store=ThreadStore(repo); tid=store.bind(lead,'telegram','account1','peer1','https://t.me/testonly',True)
            scope=dict(lead_id=lead,provider='telegram',account_id='account1',peer_id='peer1')
            def event(i,d): return dict(id=str(i),direction=d,timestamp='2026-11-08T10:00:00Z')
            store.ingest(tid,scope,[event(1,'incoming'),event(10,'incoming'),event(11,'outgoing')],{})
            stamp=datetime.now(timezone.utc).isoformat()
            cov=dict(complete=True,since='2026-11-08T10:00:00Z',through=stamp,checked_at=stamp,
                reconcile=dict(kind='telegram_latest_ids',min_id=10,observed_ids=['10']))
            store.ingest(tid,scope,[event(10,'incoming')],cov)
            result=store.read(tid)
            self.assertEqual(result['reply']['state'],'replied')
            self.assertFalse(result['messages'][0].get('deleted',False))
            self.assertTrue(next(m for m in result['messages'] if m['id']=='11')['deleted'])
            for bad in [dict(cov,reconcile={'kind':'telegram_latest_ids','min_id':False,'observed_ids':[]}),
                        dict(cov,reconcile={'kind':'telegram_latest_ids','min_id':10,'observed_ids':['11']}),
                        dict(cov,error='unavailable'),
                        dict(cov,reconcile={'kind':'telegram_latest_ids','min_id':9,'observed_ids':['10']})]:
                with self.assertRaises(ValueError): store.ingest(tid,scope,[event(10,'incoming')],bad)
            self.assertEqual(store.read(tid),result)

    def test_invalid_adapter_metadata_is_rejected_atomically(self):
        import tempfile
        from pathlib import Path
        from lead_workspace import LeadWorkspace
        from message_threads import ThreadStore
        from test_lead_workspace import job
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'test.sqlite3')
            lead=repo.import_selected(job(),['org:1'])[0]
            store=ThreadStore(repo)
            tid=store.bind(lead,'telegram','account1','peer1','https://t.me/testonly',True)
            scope=dict(lead_id=lead,provider='telegram',account_id='account1',peer_id='peer1')
            event=dict(id='m1',direction='incoming',timestamp='2026-11-08T10:00:00Z',text='retained')
            store.ingest(tid,scope,[event],{})
            invalid_coverage=[{'complete':'false'},{'history_complete':1},{'since':False},
                {'checked_at':3},{'error':['secret']},
                {'since':'2026-11-08T12:00:00Z','through':'2026-11-08T10:00:00Z'},
                {'through':'2026-11-08T12:00:00Z','checked_at':'2026-11-08T10:00:00Z'},
                {'checked_at':'2999-01-01T00:00:00Z'}, {'mailboxes':[]},
                {'mailboxes':{'INBOX':{'uidvalidity':'bad'}}},
                {'mailboxes':{'../bad':{'uidvalidity':'10'}}} ]
            for coverage in invalid_coverage:
                with self.subTest(coverage=coverage):
                    with self.assertRaises(ValueError): store.ingest(tid,scope,[dict(event,text='overwrite')],coverage)
            for change in [{'id':'../private'},{'id':'x\u0000y'},{'timestamp':3},{'deleted':'false'},
                           {'edited':1},{'references':'<root@test>'},{'in_reply_to':[]},
                           {'message_id':'bad'},{'uidvalidity':False},{'addresses':'hello@example.test'},{'mailbox':[]} ]:
                with self.subTest(change=change):
                    with self.assertRaises(ValueError): store.ingest(tid,scope,[dict(event,**change)],{})
            self.assertEqual(store.read(tid)['messages'],[event])
            self.assertEqual(store.read(tid)['coverage'],{})

    def test_binding_ingest_scope_and_persistence(self):
        import tempfile
        from pathlib import Path
        from lead_workspace import LeadWorkspace
        from message_threads import ThreadStore
        from test_lead_workspace import job
        with tempfile.TemporaryDirectory() as tmp:
            repo = LeadWorkspace(Path(tmp)/'test.sqlite3')
            lead = repo.import_selected(job(),['org:1'])[0]
            store = ThreadStore(repo)
            with self.assertRaises(ValueError): store.bind(lead,'telegram','account1','peer1','https://t.me/foreign',True)
            with self.assertRaises(ValueError): store.bind(lead,'telegram','account1','peer1','https://t.me/testonly',False)
            binding = store.bind(lead,'telegram','account1','peer1','https://t.me/testonly',True)
            self.assertEqual(store.bind(lead,'telegram','account1','peer1','https://t.me/testonly',True),binding)
            self.assertEqual(store.read(binding)['messages'],[])
            message = dict(id='msg1',direction='incoming',timestamp='2026-11-08T11:00:00Z',text='TESTONLY observed')
            scope = dict(lead_id=lead,provider='telegram',account_id='account1',peer_id='peer1')
            with self.assertRaises(ValueError): store.ingest(binding,dict(scope,peer_id='foreign'),[message],{})
            store.ingest(binding,scope,[message],{'complete':False,'checked_at':'2026-11-08T12:00:00Z'})
            store.ingest(binding,scope,[dict(message,text='TESTONLY edited',edited=True)],{})
            result = ThreadStore(repo).read(binding)
            self.assertEqual(len(result['messages']),1)
            self.assertTrue(result['messages'][0]['edited'])
            self.assertEqual(result['reply']['state'],'not_checked')
            self.assertTrue(result['reply']['observed_reply'])
            self.assertEqual(len(store.for_lead(lead)),1)
            with self.assertRaises(ValueError): store.bind(lead,'telegram','../account','peer','https://t.me/testonly',True)
            self.assertEqual(repo.get(lead)['status'],'new')

class EmailChainTest(unittest.TestCase):
    def test_selected_root_cross_folder_epochs_and_persisted_read(self):
        import tempfile
        from pathlib import Path
        from lead_workspace import LeadWorkspace
        from message_threads import ThreadStore
        from test_lead_workspace import job
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'test.sqlite3');lead=repo.import_selected(job(),['org:1'])[0]
            store=ThreadStore(repo);tid=store.bind(lead,'email','account1','peer1','hello@example.test',True)
            scope=dict(lead_id=lead,provider='email',account_id='account1',peer_id='peer1')
            root=dict(id='INBOX:10:1',message_id='<root@test>',addresses=['hello@example.test'],mailbox='INBOX',uidvalidity='10',direction='incoming',timestamp='2026-11-08T10:00:00Z')
            child=dict(root,id='sent-abc:20:2',mailbox='sent-abc',uidvalidity='20',message_id='<child@test>',in_reply_to='<root@test>',direction='outgoing')
            other=dict(root,id='INBOX:10:3',message_id='<unrelated@test>')
            old=dict(root,id='INBOX:9:1',uidvalidity='9')
            coverage=dict(complete=False,mailboxes={'INBOX':{'uidvalidity':'10'},'sent-abc':{'uidvalidity':'20'}})
            store.ingest(tid,scope,[root,child,other,old],coverage)
            result=store.read(tid,root_message_id='<root@test>')
            self.assertEqual({m['message_id'] for m in result['messages']},{'<root@test>','<child@test>'})
            self.assertEqual(len(result['messages']),2)
            self.assertEqual(result['reply']['state'],'not_checked')
            self.assertEqual(result['root_message_id'],'<root@test>')

    def test_chain_scope_validation_and_transitive_order(self):
        from message_threads import select_email_chain
        root=dict(id='1',message_id='<root@test>',addresses=['hello@example.test'],uidvalidity='10')
        child=dict(root,id='2',message_id='<child@test>',in_reply_to='<root@test>')
        grandchild=dict(root,id='3',message_id='<grand@test>',in_reply_to='<child@test>')
        self.assertEqual(select_email_chain([grandchild,child,root],'hello@example.test','<root@test>','10'),[grandchild,child,root])
        for endpoint,seed,epoch in [(None,'<root@test>','10'),('hello@example.test','root','10'),('hello@example.test','<root@test>',None)]:
            with self.subTest(endpoint=endpoint,seed=seed,epoch=epoch):
                with self.assertRaises(ValueError): select_email_chain([root],endpoint,seed,epoch)
        with self.assertRaises(ValueError): select_email_chain([dict(root,references='<root@test>')],'hello@example.test','<root@test>','10')

    def test_email_uidvalidity_epochs_do_not_overwrite_same_uid(self):
        import tempfile
        from pathlib import Path
        from lead_workspace import LeadWorkspace
        from message_threads import ThreadStore
        from test_lead_workspace import job
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'test.sqlite3');lead=repo.import_selected(job(),['org:1'])[0]
            store=ThreadStore(repo);tid=store.bind(lead,'email','account1','peer1','hello@example.test',True)
            scope=dict(lead_id=lead,provider='email',account_id='account1',peer_id='peer1')
            event=dict(id='1',message_id='<root@test>',addresses=['hello@example.test'],uidvalidity='10',direction='incoming',timestamp='2026-11-08T10:00:00Z')
            store.ingest(tid,scope,[event],{})
            store.ingest(tid,scope,[dict(event,uidvalidity='11',message_id='<new@test>')],{})
            self.assertEqual(len(store.read(tid)['messages']),2)
            with self.assertRaises(ValueError): store.ingest(tid,scope,[dict(event,addresses=['foreign@example.test'])],{})
            with self.assertRaises(ValueError): store.ingest(tid,scope,[dict(id='2',direction='incoming',timestamp=event['timestamp'])],{})

    def test_message_id_chain_and_verified_address_not_subject_select_email(self):
        from message_threads import select_email_chain
        root=dict(id='1',message_id='<root@test>',addresses=['hello@example.test'],references=[],subject='Same',uidvalidity='10')
        reply=dict(id='2',message_id='<reply@test>',addresses=['hello@example.test'],in_reply_to='<root@test>',references=['<root@test>'],subject='Changed',uidvalidity='10')
        unrelated=dict(id='3',message_id='<other@test>',addresses=['hello@example.test'],references=[],subject='Same',uidvalidity='10')
        foreign=dict(id='4',message_id='<foreign@test>',addresses=['foreign@example.test'],references=['<root@test>'],uidvalidity='10')
        selected=select_email_chain([reply,unrelated,foreign,root],'hello@example.test','<root@test>','10')
        self.assertEqual({x['message_id'] for x in selected},{'<root@test>','<reply@test>'})
        self.assertEqual(select_email_chain([root,reply],'hello@example.test','<root@test>','11'),[])
        self.assertEqual(select_email_chain([unrelated],'hello@example.test','<root@test>','10'),[])

if __name__ == '__main__': unittest.main()
