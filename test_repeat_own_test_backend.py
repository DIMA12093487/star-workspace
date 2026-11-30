"""Own-test repeats on temporary SQLite and synthetic adapters only."""
import unittest
from test_test_outbound import TestOwnOutbound as Fixture
from mailing_campaigns import Conflict, MailingCampaigns


class TestIndependentOwnActions(unittest.TestCase):
    setUp = Fixture.setUp

    def test_changed_template_same_action_conflicts(self):
        template=self.repo.save_template('whatsapp','one',self.body['text'])
        payload={**self.body,'template_id':template['id'],'idempotency_key':'template-action'}
        self.assertEqual(self.service.start(payload)['status'],'accepted')
        other=self.repo.save_template('whatsapp','two',self.body['text'])
        with self.assertRaises(Conflict):
            self.service.start({**payload,'template_id':other['id']})
        self.assertEqual(len(self.sent),1)

    def test_accepted_receipt_queryable_through_campaign_after_restart(self):
        result=self.service.start({**self.body,'idempotency_key':'receipt-query'})
        restarted=MailingCampaigns(self.repo.path)
        item=restarted.campaign(result['id'])['items'][0]
        self.assertEqual(item.get('provider_message_id'),'fixture-message-1')
        self.assertEqual(item['status'],'accepted')
        self.assertNotIn('claim_token',item)
        self.assertNotIn('delivered',item)

    def test_restart_replays_accepted_but_new_key_sends_again(self):
        payload={**self.body,'idempotency_key':'before-restart'}
        self.assertEqual(self.service.start(payload)['status'],'accepted')
        self.service.repository=MailingCampaigns(self.repo.path)
        self.assertEqual(self.service.start(payload)['status'],'accepted')
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.service.start({**payload,'idempotency_key':'after-restart'})['status'],'accepted')
        self.assertEqual(len(self.sent),2)
        with self.assertRaises(Conflict):self.service.start({**payload,'text':'changed'})
        self.assertEqual(len(self.sent),2)

    def test_unknown_restart_blocks_new_key_even_rotated_account(self):
        self.service.adapters.available=lambda *args:{'ready':True}
        def ambiguous(*args):
            self.sent.append(args)
            raise TimeoutError('Synthetic uncertain submission')
        self.service.adapters.send=ambiguous
        payload={**self.body,'idempotency_key':'unknown-restart'}
        self.assertEqual(self.service.start(payload)['status'],'unknown')
        self.service.repository=MailingCampaigns(self.repo.path)
        self.assertEqual(self.service.start(payload)['status'],'unknown')
        self.assertEqual(self.service.start({**payload,'idempotency_key':'new-rotated','account_ids':['second-owned']})['status'],'skipped')
        self.assertEqual(len(self.sent),1)
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT status FROM mailing_test_claims').fetchone()[0],'quarantined')

    def test_overlapping_different_key_suppressed_while_channels_independent(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        entered,release=Event(),Event()
        original=self.service.adapters.send
        def blocked(channel,*args):
            if channel=='whatsapp':
                entered.set()
                if not release.wait(10):raise TimeoutError('Test release missing')
            return original(channel,*args)
        self.service.adapters.send=blocked
        self.service.adapters.available=lambda *args:{'ready':True}
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.service.start,{**self.body,'idempotency_key':'in-progress'})
            try:
                self.assertTrue(entered.wait(5))
                for account in ('owned','second-owned'):
                    result=self.service.start({**self.body,'idempotency_key':'overlap-'+account,'account_ids':[account]})
                    self.assertEqual(result['status'],'skipped')
                self.assertFalse(self.service.preview(self.body)['outbound_allowed'])
                self.assertEqual(self.service.start({**self.body,'channel':'telegram','idempotency_key':'parallel-channel'})['status'],'accepted')
                self.assertEqual(len(self.sent),1)
            finally:release.set()
            self.assertEqual(future.result(timeout=5)['status'],'accepted')
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.service.start({**self.body,'idempotency_key':'after-overlap'})['status'],'accepted')
        self.assertEqual(len(self.sent),3)
        # A suppressed action stays suppressed on replay, never queues a later send.
        self.assertEqual(self.service.start({**self.body,'idempotency_key':'overlap-owned'})['status'],'skipped')
        self.assertEqual(len(self.sent),3)

    def test_legacy_accepted_claims_preserved_and_nonaccepted_block(self):
        import json
        for status in ('accepted','quarantined','claimed','reserved','unknown'):
            with self.subTest(status=status):
                repo=MailingCampaigns(self.repo.path.parent/(status+'.sqlite'))
                self.service.repository=repo
                item,_,_=self.service._resolve(self.body)
                old=repo.reserve('whatsapp',[item],self.body['text'],'legacy-'+status)
                with repo.connection(True) as db:
                    db.execute('UPDATE mailing_claims SET status=?',(status,))
                    before=[tuple(row) for row in db.execute('SELECT * FROM mailing_claims')]
                    old_campaign=tuple(db.execute('SELECT * FROM mailing_campaigns').fetchone())
                self.service.repository=MailingCampaigns(repo.path)
                self.assertEqual(self.service.start({**self.body,'idempotency_key':'new-'+status})['status'],'accepted' if status=='accepted' else 'skipped')
                with repo.connection() as db:
                    self.assertEqual([tuple(row) for row in db.execute('SELECT * FROM mailing_claims')],before)
                    self.assertEqual(tuple(db.execute('SELECT * FROM mailing_campaigns WHERE id=?',(old['id'],)).fetchone()),old_campaign)
                self.assertEqual(repo.reserve('whatsapp',[item],'General preparation','general-'+status)['items'][0]['status'],'skipped')
        self.assertEqual(len(self.sent),1)

    def test_ordinary_preparation_cannot_bypass_test_history_or_request_flag(self):
        from mailing_campaign_http import MailingCampaignAPI
        self.assertEqual(self.service.start({**self.body,'idempotency_key':'own'})['status'],'accepted')
        item,_,_=self.service._resolve(self.body)
        self.assertTrue(self.repo.is_reserved('whatsapp',item['recipient'],item['company_id']))
        self.assertEqual(self.repo.reserve('whatsapp',[item],'General','ordinary')['items'][0]['status'],'skipped')
        api=MailingCampaignAPI(self.repo,lambda job:None,test_outbound=self.service)
        for change in (
            {'selection':[{'job_id':'other','key':'other'}]},
            {'selection':self.body['selection']+[{'job_id':'other','key':'other'}]},
            {'selection':[{'job_id':'manual:fixture','key':'wrong'}]},
            {'selection':[{'job_id':'manual:fixture','key':'manual:fixture','recipient':'other'}]},
            {'selection':'malformed'},
            {'repeat':True}, {'test_only':True}, {'allow_repeat':True},
            {'recipient':'other@example.test'}, {'account_ids':['owned','other']},
        ):
            with self.subTest(change=change):
                code,data=api.handle('POST','/api/mailings/campaigns',{**self.body,**change,'idempotency_key':'denied'})
                self.assertNotEqual(code,200)
                self.assertFalse(data.get('outbound_allowed',False))
        self.assertEqual(len(self.sent),1)

    def test_subject_same_key_conflict_new_key_independent_and_body_only_legacy_replay(self):
        def send(channel,account,endpoint,body,*,subject=''):
            self.sent.append((channel,body,subject))
            return {'status':'accepted','provider_message_id':'synthetic-'+str(len(self.sent))}
        self.service.adapters.send=send
        payload={**self.body,'channel':'email','subject':'Frozen','idempotency_key':'subject-action'}
        first=self.service.start(payload)
        with self.assertRaises(Conflict):self.service.start({**payload,'subject':'Changed'})
        self.assertEqual(self.service.start({**payload,'subject':'Changed','idempotency_key':'subject-new'})['status'],'accepted')
        self.assertEqual(self.repo.campaign(first['id'])['subject'],'Frozen')
        self.assertEqual([s[2] for s in self.sent],['Frozen','Changed'])
        # Emulate accepted pre-migration, body-only email fingerprint in general table.
        repo=MailingCampaigns(self.repo.path.parent/'body-only.sqlite')
        self.service.repository=repo
        legacy={**self.body,'channel':'email','idempotency_key':'body-only'}
        item,_,_=self.service._resolve({**legacy,'subject':'Fixture only'})
        old=repo.reserve('email',[item],legacy['text'],'body-only')
        with repo.connection(True) as db:db.execute("UPDATE mailing_claims SET status='accepted'")
        with self.assertRaisesRegex(ValueError,'Укажите тему письма'):self.service.start(legacy)
        with self.assertRaisesRegex(ValueError,'Укажите тему письма'):self.service.start({**legacy,'subject':''})
        self.assertEqual(repo.campaign(old['id'])['subject'],'')
        with repo.connection() as db:self.assertEqual(db.execute('SELECT status FROM mailing_claims').fetchone()[0],'accepted')
        self.assertEqual(len(self.sent),2)

    def test_fresh_optout_recheck_leaves_reservation_locked(self):
        original=self.repo.reserve_test
        def reserve_then_optout(*args,**kwargs):
            result=original(*args,**kwargs)
            self.lead['blocked']=True
            return result
        self.repo.reserve_test=reserve_then_optout
        with self.assertRaises(ValueError):self.service.start({**self.body,'idempotency_key':'revoked'})
        self.assertEqual(self.sent,[])
        self.lead['blocked']=False
        self.repo.reserve_test=original
        self.assertEqual(self.service.start({**self.body,'idempotency_key':'new-after-revoked'})['status'],'skipped')
        self.assertEqual(self.sent,[])

    def test_claimed_crash_lock_survives_restart_and_wrong_token_cannot_release(self):
        item,_,_=self.service._resolve(self.body)
        action=self.repo.reserve_test('whatsapp',item,self.body['text'],'crashed')
        claim=self.repo.claim_next(action['id'],authorize=lambda _:True)
        with self.assertRaises(Conflict):self.repo.record_unknown(claim['id'],'wrong-token')
        self.service.repository=MailingCampaigns(self.repo.path)
        for key in ('crashed','new-after-crash'):
            self.assertIn(self.service.start({**self.body,'idempotency_key':key})['status'],('unknown','skipped'))
        self.assertEqual(self.sent,[])
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT status FROM mailing_test_claims').fetchone()[0],'claimed')
        self.repo.record_unknown(claim['id'],claim['claim_token'])
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT status FROM mailing_test_claims').fetchone()[0],'quarantined')
        with self.assertRaises(Conflict):self.repo.record_unknown(claim['id'],claim['claim_token'])

    def test_accepted_legacy_different_identity_does_not_unlock(self):
        item,_,_=self.service._resolve(self.body)
        different={**item,'key':'different-company'}
        self.repo.reserve('whatsapp',[different],self.body['text'],'legacy-other')
        with self.repo.connection(True) as db:db.execute("UPDATE mailing_claims SET status='accepted'")
        self.assertFalse(self.service.preview(self.body)['outbound_allowed'])
        self.assertEqual(self.service.start({**self.body,'idempotency_key':'new-own'})['status'],'skipped')
        self.assertEqual(self.sent,[])

    def test_schema_upgrade_only_adds_empty_table_and_indexes(self):
        with self.repo.connection(True) as db:
            db.execute('DROP TABLE mailing_test_claims')
            before=[tuple(row) for row in db.execute('SELECT * FROM sqlite_master ORDER BY name')]
        MailingCampaigns(self.repo.path)
        with self.repo.connection() as db:
            after=[tuple(row) for row in db.execute('SELECT * FROM sqlite_master ORDER BY name')]
            added=[row for row in after if row not in before]
            self.assertTrue(all(row in after for row in before))
            self.assertEqual({row[1] for row in added},{'mailing_test_claims','mailing_test_claim_scope','sqlite_autoindex_mailing_test_claims_1'})
            self.assertEqual(db.execute('SELECT count(*) FROM mailing_test_claims').fetchone()[0],0)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_legacy_own_template_action_retains_body_only_fingerprint(self):
        template=self.repo.save_template('whatsapp','legacy',self.body['text'])
        payload={**self.body,'template_id':template['id'],'idempotency_key':'legacy-template'}
        item,_,_=self.service._resolve(payload)
        old=self.repo.reserve('whatsapp',[item],self.body['text'],'legacy-template')
        with self.repo.connection(True) as db:db.execute("UPDATE mailing_claims SET status='accepted'")
        try:result=self.service.start(payload)
        except Conflict:self.fail('Legacy own-template action fingerprint must remain replayable')
        self.assertEqual(result['id'],old['id'])
        self.assertEqual(self.sent,[])

    def test_fresh_policy_revocation_after_reserve_prevents_dispatch(self):
        original=self.repo.reserve_test
        def reserve_then_revoke(*args,**kwargs):
            result=original(*args,**kwargs)
            self.policy['enabled']=False
            return result
        self.repo.reserve_test=reserve_then_revoke
        with self.assertRaises(ValueError):self.service.start({**self.body,'idempotency_key':'policy-revoked'})
        self.assertEqual(self.sent,[])
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT status FROM mailing_test_claims').fetchone()[0],'reserved')


# Do not collect the imported fixture's tests a second time.
del Fixture
if __name__=='__main__':unittest.main()
