"""Temporary real SQLite; typed synthetic Jev responses, network forbidden."""
import socket
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from lead_workspace import LeadWorkspace, Conflict
from message_threads import ThreadStore
from test_lead_qualification import Client


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.net = patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden'))
        self.net.start(); self.addCleanup(self.net.stop)
        self.path = Path(self.tmp.name)/'isolated.sqlite3'
        self.repo = LeadWorkspace(self.path)
        self.lead = self.repo.import_selected(dict(id='job',created_at='2026-01-01T00:00:00+00:00',results=[dict(key='point',telegram=['https://t.me/synthetic'])]),['point'])[0]
        self.threads = ThreadStore(self.repo)
        self.thread = self.threads.bind(self.lead,'telegram','account','123','https://t.me/synthetic',True)
        self.clock = datetime.now(timezone.utc)
        self.client = Client()
        self.save('Пришлите стоимость')

    def save(self, text, thread=None, coverage=None):
        self.clock = datetime.now(timezone.utc)
        tid = thread or self.thread
        saved = self.threads.read(tid)
        stamp = self.clock.isoformat()
        c = dict(since=stamp,through=stamp,checked_at=stamp,complete=True,history_complete=True)
        c.update(coverage or {})
        messages = [] if text is None else [dict(id='1',direction='incoming',text=text,timestamp=stamp)]
        self.threads.ingest(tid,saved,messages,c)

    def store(self):
        from lead_qualification_store import QualificationStore
        return QualificationStore(self.repo, self.threads, client=self.client)

    def run_hook(self, store=None):
        return (store or self.store()).after_verified_sync(self.lead,self.thread,clock=self.clock)

    def test_persists_actual_core_result_reopens_caches_and_get_is_passive(self):
        result = self.run_hook()
        self.assertEqual((result['workspace_status'],result['priority']),('followup',3))
        self.assertEqual(self.repo.get(self.lead)['status'],'followup')
        self.assertEqual(result['reason'],'Компания выразила интерес к услуге')
        self.assertEqual(result['evidence_message_ids'],['1'])
        self.assertEqual(result['model_version'],'synthetic-jev-version')
        self.assertFalse(result['outbound_allowed'])
        before = self.repo.audit(self.lead)
        self.repo = LeadWorkspace(self.path); self.threads = ThreadStore(self.repo)
        reopened = self.store()
        self.assertEqual(reopened.get(self.lead,clock=self.clock)['evidence_hash'],result['evidence_hash'])
        self.run_hook(reopened)
        self.assertEqual(len(self.client.calls),1)
        self.assertEqual(self.repo.audit(self.lead),before)

    def test_manual_status_is_fixed_but_notes_do_not_fix_priority(self):
        self.repo.update(self.lead,1,dict(status='prepared',notes='Ручная заметка'))
        result = self.run_hook()
        saved = self.repo.get(self.lead)
        self.assertEqual((saved['status'],saved['priority']),('prepared',3))
        self.assertEqual(result['workspace_status'],'prepared')
        self.assertEqual(result['ai_workspace_status'],'followup')
        self.assertEqual(saved['notes'],'Ручная заметка')
        self.repo.update(self.lead,saved['revision'],dict(priority=1))
        self.save('Другая цена?')
        self.run_hook()
        self.assertEqual(self.repo.get(self.lead)['priority'],1)


    def test_stop_latches_across_accounts_even_after_interest_and_manual_status(self):
        self.client = Client(stop=.99)
        self.run_hook()
        self.assertEqual(self.repo.get(self.lead)['status'],'declined')
        saved = self.repo.get(self.lead)
        self.repo.update(self.lead,saved['revision'],dict(status='prepared'))
        other = self.threads.bind(self.lead,'telegram','other','123','https://t.me/synthetic',True)
        self.save('Пришлите цену',thread=other)
        self.client = Client()
        self.store().after_verified_sync(self.lead,other,clock=self.clock)
        result = self.store().get(self.lead,clock=self.clock)
        self.assertTrue(result['opt_out'])
        self.assertEqual(result['recommendation_code'],'do_not_contact')
        self.assertEqual(self.repo.get(self.lead)['status'],'prepared')
        self.assertFalse(result['outbound_allowed'])


    def test_get_marks_stale_unknown_without_classification_or_writes(self):
        self.run_hook()
        before = self.repo.audit(self.lead)
        result = self.store().get(self.lead,clock=self.clock+timedelta(minutes=16))
        self.assertTrue(result['unknown'])
        self.assertEqual(result['reason_code'],'insufficient_history')
        self.assertEqual(result['last_known']['ai_workspace_status'],'followup')
        self.assertEqual(self.repo.get(self.lead)['status'],'followup')
        self.assertEqual(len(self.client.calls),1)
        self.assertEqual(self.repo.audit(self.lead),before)
        self.assertNotIn('messages',result)


    def test_error_retains_last_known_and_workspace_without_retry(self):
        self.run_hook()
        before = self.repo.get(self.lead)
        self.save('Смысл изменился')
        def unavailable(**kwargs): raise RuntimeError('secret must not escape')
        self.client = unavailable
        result = self.run_hook()
        self.assertTrue(result['unknown'])
        self.assertEqual(result['reason_code'],'ai_unavailable')
        self.assertEqual(result['last_known']['ai_workspace_status'],'followup')
        self.assertNotIn('secret',str(result))
        self.assertEqual(self.repo.get(self.lead),before)
        self.assertEqual(self.run_hook()['reason_code'],'ai_unavailable')


    def test_refusal_without_optout_blocks_other_account_cached_projection(self):
        self.client = Client(refusal=.99)
        self.run_hook()
        other = self.threads.bind(self.lead,'telegram','other','123','https://t.me/synthetic',True)
        self.save('Цена?',thread=other)
        self.client = Client()
        self.store().after_verified_sync(self.lead,other,clock=self.clock)
        result = self.store().get(self.lead,clock=self.clock)
        self.assertFalse(result['opt_out'])
        self.assertTrue(result['contact_blocked'])
        self.assertEqual(result['workspace_status'],'declined')
        self.assertEqual(result['safety_evidence']['reason_code'],'explicit_refusal')
        self.assertEqual(result['safety_evidence']['evidence_message_ids'],['1'])
        self.assertEqual(result['safety_evidence']['thread_id'],self.thread)
        self.assertEqual(self.repo.get(self.lead)['status'],'declined')


    def test_revision_race_discards_result_and_keeps_manual_edit(self):
        response = Client().response
        def racing(**kwargs):
            self.repo.update(self.lead,1,dict(status='prepared',notes='concurrent'))
            return response
        self.client = racing
        with self.assertRaises(Conflict): self.run_hook()
        self.assertEqual(self.repo.get(self.lead)['status'],'prepared')
        self.assertIsNone(self.store().get(self.lead,clock=self.clock))
        self.assertEqual([a['action'] for a in self.repo.audit(self.lead)],['import','update'])

    def test_thread_edit_race_discards_result(self):
        response = Client().response
        def racing(**kwargs):
            self.save('Изменённое сообщение')
            return response
        self.client = racing
        with self.assertRaises(Conflict): self.run_hook()
        self.assertEqual(self.repo.get(self.lead)['status'],'new')
        self.assertIsNone(self.store().get(self.lead,clock=self.clock))

    def test_manual_priority_does_not_fix_status_and_cached_get_sees_later_edit(self):
        self.repo.update(self.lead,1,dict(priority=1))
        self.run_hook()
        lead = self.repo.get(self.lead)
        self.assertEqual((lead['status'],lead['priority']),('followup',1))
        self.repo.update(self.lead,lead['revision'],dict(status='client'))
        result = self.store().get(self.lead,clock=self.clock)
        self.assertEqual(result['workspace_status'],'client')
        self.assertEqual(result['ai_workspace_status'],'followup')
        self.assertEqual(len(self.client.calls),1)

    def test_blocked_manual_status_and_optout_survive_unknown(self):
        self.repo.update(self.lead,1,dict(status='blocked'))
        self.run_hook()
        self.save('Неясная реплика',coverage=dict(history_complete=False))
        result = self.run_hook()
        self.assertTrue(result['unknown'])
        self.assertTrue(result['opt_out'])
        self.assertTrue(result['contact_blocked'])
        self.assertEqual(self.repo.get(self.lead)['status'],'blocked')
        self.assertEqual(len(self.client.calls),1)

    def test_complete_empty_history_new_and_ambiguous_never_erases_workspace(self):
        with self.repo.connection() as db:
            db.execute('DELETE FROM workspace_messages WHERE thread_id=?',(self.thread,))
        self.save(None)
        result = self.run_hook()
        self.assertEqual(result['workspace_status'],'new')
        self.assertEqual(self.client.calls,[])
        self.save('Пока ничего не решили')
        self.client = Client(confidence=.55)
        result = self.run_hook()
        self.assertTrue(result['unknown'])
        self.assertEqual(self.repo.get(self.lead)['status'],'new')
        self.run_hook()
        self.assertEqual(len(self.client.calls),1)

    def test_wrong_selected_lead_is_rejected_before_classifier(self):
        other = self.repo.import_selected(dict(id='job2',created_at=self.clock.isoformat(),results=[dict(key='other')]),['other'])[0]
        with self.assertRaises(ValueError):
            self.store().after_verified_sync(other,self.thread,clock=self.clock)
        self.assertEqual(self.client.calls,[])

    def test_incomplete_sync_unknown_preserves_messages_and_last_success(self):
        self.run_hook()
        before = self.threads.read(self.thread)['messages']
        self.save('Пришлите стоимость',coverage=dict(error='provider_unavailable',complete=False))
        result = self.run_hook()
        self.assertTrue(result['unknown'])
        self.assertEqual(result['last_known']['ai_workspace_status'],'followup')
        self.assertEqual(self.threads.read(self.thread)['messages'][0]['text'],before[0]['text'])
        self.assertEqual(self.repo.get(self.lead)['status'],'followup')
        self.assertEqual(len(self.client.calls),1)


    def test_passive_get_reflects_new_manual_block_without_sync(self):
        self.run_hook()
        lead = self.repo.get(self.lead)
        self.repo.update(self.lead,lead['revision'],dict(status='blocked'))
        result = self.store().get(self.lead,clock=self.clock)
        self.assertTrue(result['contact_blocked'])
        self.assertTrue(result['opt_out'])
        self.assertEqual(result['workspace_status'],'blocked')
        self.assertEqual(len(self.client.calls),1)


    def test_recorded_real_synthetic_jev_responses_replay_without_network(self):
        import json
        evidence = json.loads((Path(__file__).parent/'scratch'/'qualification-evidence-final.json').read_text(encoding='utf-8'))
        expected = ['followup',None,None]
        for index, entry in enumerate(evidence['results']):
            with self.subTest(case=entry['case']):
                self.save(entry['synthetic_messages'][0]['text'])
                response = evidence['responses'][index]
                self.client = lambda **kwargs: response
                result = self.run_hook()
                self.assertEqual(result['ai_workspace_status'],expected[index])
                self.assertEqual(result['model_version'],'jev-1.14.0')
                self.assertFalse(result['outbound_allowed'])
                if index == 1:
                    # Recorded refusal scored .76/.56, below the actual core gate.
                    self.assertTrue(result['unknown'])
                    self.assertEqual(result['reason_code'],'ambiguous')


if __name__ == '__main__': unittest.main()
