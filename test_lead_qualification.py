"""Isolated qualification tests; all identities and messages are synthetic."""
import unittest
from datetime import datetime, timezone
import lead_qualification as q

NOW = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)
STAMP = NOW.isoformat()

def lead():
    return dict(id='synthetic-lead', status='new', priority=0,
                facts={'telegram':['https://t.me/synthetic_company']})

def thread(messages=None):
    return dict(id='synthetic-thread', lead_id='synthetic-lead', provider='telegram',
                account_id='synthetic-account', peer_id='12345',
                endpoint='https://t.me/synthetic_company', approved_at=STAMP,
                coverage=dict(complete=True, history_complete=True,
                              since='2026-11-10T10:00:00+00:00', through=STAMP, checked_at=STAMP),
                messages=messages or [])

def msg(text, id='1', direction='incoming'):
    return dict(id=id, direction=direction, text=text, timestamp=STAMP)

class Client:
    def __init__(self, status='interested', stop=0.01, refusal=0.01, confidence=0.99, priority='high'):
        self.calls=[]
        self.response=dict(model='synthetic-jev-version', answers={
            'stop':dict(type='noul',noul=stop), 'refusal':dict(type='noul',noul=refusal),
            'business':dict(type='choice',choice=status,confidence=confidence,probabilities={status:confidence}),
            'priority':dict(type='choice',choice=priority,confidence=confidence,probabilities={priority:confidence})})
    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.response

class QualificationTests(unittest.TestCase):
    def test_empty_saved_thread_is_new_without_network(self):
        c=Client()
        result=q.qualify_thread(lead(),thread(),client=c,clock=NOW)
        self.assertEqual(result['status'],'new')
        self.assertFalse(result['unknown'])
        self.assertEqual(c.calls,[])
        self.assertEqual(result['evidence_message_ids'],[])

    def test_only_fresh_complete_approved_bounded_saved_evidence_is_eligible(self):
        variants=[]
        for key,value in [('approved_at',''),('lead_id','other'),('endpoint','https://t.me/other')]:
            t=thread([msg('Здравствуйте')]); t[key]=value; variants.append(t)
        for change in [dict(checked_at='2026-11-09T12:00:00+00:00'),dict(history_complete=False),dict(error='sync_failed'),dict(through='2026-11-09T12:00:00+00:00')]:
            t=thread([msg('Здравствуйте')]); t['coverage'].update(change); variants.append(t)
        variants.append(thread([msg('a'*10000)]))
        variants.append(thread([msg('a',str(i)) for i in range(51)]))
        variants.append(thread([msg('one'),msg('conflicting')]))
        for t in variants:
            with self.subTest(thread=t['id'],coverage=t['coverage']):
                c=Client(); r=q.qualify_thread(lead(),t,client=c,clock=NOW)
                self.assertTrue(r['unknown']); self.assertEqual(c.calls,[])

    def test_interest_uses_one_atomic_batch_and_grounded_fixed_reason(self):
        c=Client(); t=thread([msg('Нам нужна работа с отзывами. Пришлите стоимость.')])
        r=q.qualify_thread(lead(),t,client=c,clock=NOW)
        self.assertEqual(r['status'],'followup'); self.assertEqual(r['priority'],3)
        self.assertFalse(r['unknown']); self.assertEqual(len(c.calls),1)
        self.assertEqual(set(c.calls[0]['questions']),{'stop','refusal','business','priority'})
        self.assertEqual(r['reason_code'],'expressed_interest'); self.assertEqual(r['evidence_message_ids'],['1'])
        self.assertEqual(r['model_version'],'synthetic-jev-version'); self.assertEqual(len(r['evidence_hash']),64)
        self.assertNotIn('synthetic-account',c.calls[0]['state'])

    def test_confidence_gates_and_stop_take_precedence_over_positive_classification(self):
        cases=[(Client(stop=.99), 'refused',True), (Client(refusal=.99),'refused',False),
               (Client(confidence=.55),None,False),(Client(stop=.5),None,False),
               (Client(status='unknown',priority='unknown'),None,False),
               (Client(status='refused',refusal=.01),None,False),
               (Client(status='client'),'client',False)]
        for c,status,optout in cases:
            r=q.qualify_thread(lead(),thread([msg('synthetic evidence')]),client=c,clock=NOW)
            self.assertEqual(r['status'],status); self.assertEqual(r['unknown'],status is None)
            self.assertEqual(r['opt_out'],optout)
            if status=='refused': self.assertEqual(r['workspace_status'],'declined')

    def test_unchanged_thread_reuses_evaluation_but_stale_coverage_does_not(self):
        c=Client(); t=thread([msg('Цена?'),msg('Цена?')])
        r=q.qualify_thread(lead(),t,client=c,clock=NOW)
        again=q.qualify_thread(lead(),t,client=c,clock=NOW,previous=r)
        self.assertEqual(len(c.calls),1); self.assertEqual(again,r)
        t['messages'][0]['text']='Новая цена?'; t['messages']=t['messages'][:1]
        q.qualify_thread(lead(),t,client=c,clock=NOW,previous=r)
        self.assertEqual(len(c.calls),2)
        t['coverage']['history_complete']=False
        self.assertTrue(q.qualify_thread(lead(),t,client=c,clock=NOW,previous=r)['unknown'])

    def test_manual_fields_and_prior_optout_survive_ai_cache_and_stale_evidence(self):
        l=lead(); l.update(status='prepared',priority=1)
        c=Client(); t=thread([msg('Цена?')])
        r=q.qualify_thread(l,t,client=c,clock=NOW,manual_fields={'status','priority'})
        self.assertEqual((r['status'],r['priority']),('prepared',1))
        prior=q.qualify_thread(lead(),t,client=c,clock=NOW)
        prior['opt_out']=True
        cached=q.qualify_thread(l,t,client=c,clock=NOW,previous=prior,manual_fields={'status','priority'})
        self.assertEqual((cached['status'],cached['priority']),('prepared',1)); self.assertTrue(cached['opt_out'])
        t['coverage']['complete']=False
        stale=q.qualify_thread(l,t,client=c,clock=NOW,previous=prior,manual_fields={'status'})
        self.assertTrue(stale['unknown']); self.assertTrue(stale['opt_out']); self.assertEqual(stale['status'],'prepared')

    def test_unavailable_or_malformed_ai_is_honest_unknown_without_retry(self):
        def unavailable(**kwargs): raise RuntimeError('synthetic secret must not escape')
        clients=[unavailable,lambda **kw: {},lambda **kw: dict(model='bad',answers={})]
        c=Client(); c.response['answers']['business']['confidence']=float('nan'); clients.append(c)
        for client in clients:
            r=q.qualify_thread(lead(),thread([msg('Цена?')]),client=client,clock=NOW)
            self.assertTrue(r['unknown']); self.assertIsNone(r['status'])
            self.assertNotIn('secret',str(r)); self.assertEqual(r['reason_code'],'ai_unavailable')

    def test_installed_client_adapter_enforces_no_retry_and_short_timeout(self):
        calls=[]
        def installed(**kwargs): calls.append(kwargs); return {'model':'test','answers':{}}
        adapter=q.InstalledJevAdapter(installed)
        self.assertEqual(adapter(state='{}',questions={})['model'],'test')
        self.assertEqual(calls[0]['max_retries'],0); self.assertEqual(calls[0]['timeout'],30.0)

    def test_authorized_temporary_saved_binding_roundtrip(self):
        import tempfile
        from pathlib import Path
        from lead_workspace import LeadWorkspace
        from message_threads import ThreadStore
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'synthetic.sqlite3')
            ids=repo.import_selected(dict(id='synthetic-job',created_at=STAMP,kind='maps',results=[
                dict(key='synthetic-key',accepted=True,telegram=['https://t.me/synthetic_company'])]),['synthetic-key'])
            store=ThreadStore(repo)
            binding=store.bind(ids[0],'telegram','synthetic-account','12345','https://t.me/synthetic_company',True)
            saved=store.read(binding)
            store.ingest(binding,{k:saved[k] for k in ('lead_id','provider','account_id','peer_id')},[msg('Пришлите стоимость')],thread()['coverage'])
            from datetime import timedelta
            clock=datetime.now(timezone.utc)+timedelta(seconds=1)
            saved=store.read(binding)
            saved['coverage']['checked_at']=clock.isoformat(); saved['coverage']['through']=clock.isoformat()
            r=q.qualify_thread(repo.get(ids[0]),saved,client=Client(),clock=clock)
            self.assertEqual(r['status'],'followup')

    def test_email_epoch_mismatch_and_outgoing_only_are_not_business_evidence(self):
        t=thread([msg('Закажите сейчас',direction='outgoing')]); c=Client()
        r=q.qualify_thread(lead(),t,client=c,clock=NOW)
        self.assertTrue(r['unknown']); self.assertEqual(c.calls,[])
        l=lead(); l['facts']={'emails':['synthetic@example.invalid']}
        t=thread([dict(msg('Цена?'),uidvalidity='1',addresses=['other@example.invalid'])])
        t.update(provider='email',endpoint='synthetic@example.invalid')
        t['coverage']['mailboxes']={'INBOX':{'uidvalidity':'2'}}
        r=q.qualify_thread(l,t,client=c,clock=NOW)
        self.assertTrue(r['unknown']); self.assertEqual(c.calls,[])

    def test_documented_point_eight_stop_gate_accepts_recorded_jev_refusal(self):
        c=Client(status='refused',stop=.82,refusal=.62,priority='low')
        r=q.qualify_thread(lead(),thread([msg('Нет, ваши услуги нам не нужны. Больше нам не пишите.')]),client=c,clock=NOW)
        self.assertEqual(r['status'],'refused'); self.assertTrue(r['opt_out']); self.assertEqual(r['confidence'],.82)

    def test_recommendations_are_fixed_labels_and_never_authorize_outbound(self):
        r=q.qualify_thread(lead(),thread([msg('Цена?')]),client=Client(),clock=NOW)
        self.assertEqual(r['recommendation_code'],'review_offer')
        self.assertEqual(r['recommendation'],'Подготовить предложение для ручной проверки')
        self.assertFalse(r['outbound_allowed'])
        r=q.qualify_thread(lead(),thread([msg('Стоп')]),client=Client(stop=.99),clock=NOW)
        self.assertEqual(r['recommendation_code'],'do_not_contact')

    def test_response_requires_model_version_and_typed_answers(self):
        for change in ['model','type']:
            c=Client()
            if change=='model': c.response.pop('model')
            else: c.response['answers']['business']['type']='score'
            r=q.qualify_thread(lead(),thread([msg('Цена?')]),client=c,clock=NOW)
            self.assertTrue(r['unknown']); self.assertEqual(r['reason_code'],'ai_unavailable')

    def test_releasing_manual_override_restores_cached_ai_proposal(self):
        l=lead(); l.update(status='prepared',priority=1); c=Client(); t=thread([msg('Цена?')])
        fixed=q.qualify_thread(l,t,client=c,clock=NOW,manual_fields={'status','priority'})
        r=q.qualify_thread(l,t,client=c,clock=NOW,previous=fixed)
        self.assertEqual((r['status'],r['priority']),('followup',3)); self.assertEqual(len(c.calls),1)

if __name__=='__main__': unittest.main()
