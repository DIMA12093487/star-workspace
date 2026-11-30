"""TESTONLY domain acceptance: real isolated Store/SQLite, never live runtime."""
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from server import Store

OWNER = {'id':'local-owner','name':'Дима','role':'owner'}
M1 = {'id':'testonly-manager-1','name':'TESTONLY Менеджер','role':'manager'}
M2 = {'id':'testonly-manager-2','name':'TESTONLY Другой','role':'manager'}

class CoreTests(unittest.TestCase):
    def setUp(self):
        from crm_core import Core
        self.tmp = tempfile.TemporaryDirectory(prefix='TESTONLY-crm-')
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.addCleanup(lambda: self.store.close())
        self.core = Core(self.store)

    def act(self, action, body, actor=OWNER):
        return self.core.execute(action, body, actor)

    def customer(self, **fields):
        return self.act('customer.create', {'name':'TESTONLY Компания', **fields})['customer']

    def test_customer_overlay_revision_and_persistence(self):
        from crm_core import Core, CRMConflict
        c = self.customer(phone='', email='', notes='Исходное')
        self.assertEqual(c['revision'], 0)
        self.assertEqual(c['assigned_to'], 'local-owner')
        c2 = self.act('customer.update', {'id':c['id'], 'revision':0, 'notes':'Локальная заметка'})['customer']
        self.assertEqual(c2['revision'], 1)
        with self.assertRaises(CRMConflict):
            self.act('customer.update', {'id':c['id'], 'revision':0, 'name':'stale'})
        self.assertEqual(Core(self.store).snapshot(OWNER)['customers'], [c2])
        self.assertEqual(self.store.leads(), [])
        self.assertEqual(self.store.jobs(), [])
        self.assertEqual(self.core.snapshot(OWNER)['employees'], [dict(id='local-owner',name='Дима',role='owner',active=True)])

    def managers(self):
        for actor in (M1, M2):
            self.act('employee.upsert', {**actor, 'active':True})

    def test_customer_scope_assignment_and_strict_payloads(self):
        self.managers()
        a = self.customer(assigned_to=M1['id'])
        b = self.customer(assigned_to=M2['id'])
        self.assertEqual([c['id'] for c in self.core.snapshot(M1)['customers']], [a['id']])
        with self.assertRaises(PermissionError):
            self.act('customer.update', {'id':b['id'],'revision':0,'notes':'forbidden'}, M1)
        for target in (M2['id'], 'local-owner', None):
            with self.assertRaises(PermissionError):
                self.act('customer.create', {'name':'TESTONLY Hijack','assigned_to':target}, M1)
            with self.assertRaises(PermissionError):
                self.act('customer.update', {'id':a['id'],'revision':0,'assigned_to':target}, M1)
        own = self.act('customer.create', {'name':'TESTONLY Own'}, M1)['customer']
        self.assertEqual(own['assigned_to'], M1['id'])
        with self.assertRaises(ValueError):
            self.customer(assigned_to='missing')
        for extra in ('role','actor','source_status','source_fields'):
            with self.assertRaises(ValueError):
                self.customer(**{extra:'evil'})
        for name in ('', '   ', None, 5, 'x\x00'):
            with self.assertRaises(ValueError):
                self.customer(name=name)
        with self.assertRaises(PermissionError):
            self.act('employee.upsert', {**M2,'active':False}, M1)
        with self.assertRaises(ValueError):
            self.act('employee.upsert', {'id':'fake-owner','name':'bad','role':'owner','active':True})
        self.act('employee.upsert', {**M1,'active':False})
        with self.assertRaises(PermissionError):
            self.core.snapshot(M1)
        with self.assertRaises(PermissionError):
            self.core.snapshot({'id':'forged','role':'owner'})

    def deal(self, customer=None, **fields):
        c = customer or self.customer()
        return self.act('deal.create', {'customer_id':c['id'],'title':'TESTONLY Услуга', **fields})['deal']

    def test_multiple_deals_funnel_revisions_scope_audit_and_money_validation(self):
        from crm_core import CRMConflict
        self.managers()
        c = self.customer()
        a = self.deal(c, assigned_to=M1['id'])
        b = self.deal(c, amount_kopeks=12345, assigned_to=M2['id'])
        snap = self.core.snapshot(M1)
        self.assertEqual([x['id'] for x in snap['customers']], [c['id']])
        self.assertEqual([x['id'] for x in snap['deals']], [a['id']])
        self.assertIsNone(a['amount_kopeks'])
        self.assertEqual(a['currency'], 'RUB')
        self.assertEqual(len(self.core.snapshot(OWNER)['deals']), 2)
        stages = self.core.snapshot(OWNER)['stages']
        ids = ['new','contacted','trial','negotiation','in_progress','awaiting_payment','paid','historical','hold','lost']
        self.assertEqual([s['id'] for s in stages], ids)
        self.assertTrue(all(s['title'] and s['color'].startswith('#') for s in stages))
        for stage in (s for s in ids if s not in ('new','paid')):
            a = self.act('deal.move', {'id':a['id'],'revision':a['revision'],'stage':stage,'note':'TESTONLY переход'}, M1)['deal']
        self.assertEqual(a['stage'], 'lost')
        self.assertEqual([e['data']['to'] for e in a['history'] if e['type']=='stage_changed'], [s for s in ids if s not in ('new','paid')])
        with self.assertRaises(CRMConflict):
            self.act('deal.move', {'id':a['id'],'revision':0,'stage':'new'}, M1)
        with self.assertRaises(PermissionError):
            self.act('deal.update', {'id':b['id'],'revision':0,'title':'bad'}, M1)
        with self.assertRaises(PermissionError):
            self.act('deal.update', {'id':a['id'],'revision':a['revision'],'assigned_to':M2['id']}, M1)
        other = self.customer(assigned_to=M2['id'])
        with self.assertRaises(PermissionError):
            self.act('deal.create', {'customer_id':other['id'],'title':'steal'}, M1)
        for amount in (-1, 1.5, True, '10', float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                self.deal(c, amount_kopeks=amount)
            with self.assertRaises(ValueError):
                self.act('deal.update', {'id':a['id'],'revision':a['revision'],'amount_kopeks':amount})
        with self.assertRaises(ValueError):
            self.act('deal.move', {'id':b['id'],'revision':b['revision'],'stage':'paid'})
        a = self.act('deal.update', {'id':a['id'],'revision':a['revision'],'title':'TESTONLY Обновлено','source':'inbound','campaign_id':'TESTONLY-C'})['deal']
        self.assertEqual(a['source'], 'inbound')
        self.assertEqual(a['history'][-1]['type'], 'deal_updated')
        self.assertEqual(a['history'][-1]['actor_id'], OWNER['id'])
        with self.assertRaises(ValueError):
            self.act('deal.create', {'customer_id':c['id'],'title':'bad','stage':'paid'})

    def test_tasks_due_completion_link_scope_and_idempotent_stage_rule(self):
        from crm_core import CRMConflict
        self.managers()
        c = self.customer(assigned_to=M1['id'])
        d = self.deal(c, assigned_to=M1['id'])
        initial = self.core.snapshot(M1)['tasks']
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]['rule_stage'], 'new')
        self.assertIsNotNone(initial[0]['due_at'])
        d = self.act('deal.move', {'id':d['id'],'revision':d['revision'],'stage':'contacted'}, M1)['deal']
        count = len(self.core.snapshot(M1)['tasks'])
        again = self.act('deal.move', {'id':d['id'],'revision':d['revision'],'stage':'contacted'}, M1)['deal']
        self.assertEqual(again, d)
        self.assertEqual(len(self.core.snapshot(M1)['tasks']), count)
        d = self.act('deal.move', {'id':d['id'],'revision':d['revision'],'stage':'new'}, M1)['deal']
        self.assertEqual(len(self.core.snapshot(M1)['tasks']), count)
        task = self.act('task.create', {'title':'TESTONLY Перезвонить','deal_id':d['id'],'due_at':'2026-01-02T10:00:00+03:00'}, M1)['task']
        self.assertEqual(task['customer_id'], c['id'])
        self.assertEqual(task['due_at'], '2026-01-02T07:00:00+00:00')
        task = self.act('task.update', {'id':task['id'],'revision':0,'status':'done'}, M1)['task']
        self.assertIsNotNone(task['completed_at'])
        task = self.act('task.update', {'id':task['id'],'revision':1,'status':'open','due_at':None}, M1)['task']
        self.assertIsNone(task['completed_at'])
        self.assertIsNone(task['due_at'])
        with self.assertRaises(CRMConflict):
            self.act('task.update', {'id':task['id'],'revision':0,'status':'done'}, M1)
        with self.assertRaises(PermissionError):
            self.act('task.update', {'id':task['id'],'revision':2,'status':'done'}, M2)
        for date in ('2026-01-02', '2026-01-02T10:00:00', 'nonsense', 1, float('nan'), '2026-02-30T10:00:00Z'):
            with self.assertRaises(ValueError):
                self.act('task.create', {'title':'TESTONLY bad','due_at':date}, M1)
        other = self.customer(assigned_to=M2['id'])
        with self.assertRaises(ValueError):
            self.act('task.create', {'title':'bad','customer_id':other['id'],'deal_id':d['id']})
        with self.assertRaises(PermissionError):
            self.act('task.create', {'title':'bad','customer_id':other['id']}, M1)
        with self.assertRaises(PermissionError):
            self.act('task.create', {'title':'bad','assigned_to':M2['id']}, M1)
        standalone = self.act('task.create', {'title':'TESTONLY Самостоятельная'}, M2)['task']
        self.assertIsNone(standalone['deal_id'])
        self.assertNotIn(standalone['id'], [t['id'] for t in self.core.snapshot(M1)['tasks']])

    def payment(self, deal, amount, **fields):
        return self.act('payment.record', {'deal_id':deal['id'],'amount_kopeks':amount,'paid_at':'2026-10-01T10:00:00Z','operation_key':uuid.uuid4().hex, **fields})

    def test_payment_partial_full_idempotency_conflict_and_free_trial(self):
        from crm_core import CRMConflict
        self.managers()
        d = self.deal(amount_kopeks=10000, assigned_to=M1['id'])
        first = self.payment(d, 4000)
        self.assertEqual(first['deal']['stage'], 'new')
        self.assertEqual(first['deal']['received_kopeks'], 4000)
        self.assertEqual(first['deal']['outstanding_kopeks'], 6000)
        p = first['payment']
        payload = {k:p[k] for k in ('deal_id','amount_kopeks','paid_at','reference','operation_key')}
        self.assertEqual(self.act('payment.record', payload)['payment'], p)
        self.assertEqual(len(self.core.snapshot(OWNER)['deals'][0]['history']), len(first['deal']['history']))
        with self.assertRaises(CRMConflict):
            self.act('payment.record', {**payload,'amount_kopeks':4001})
        with self.assertRaises(PermissionError):
            self.act('payment.record', payload, M1)
        with self.assertRaises(ValueError):
            self.act('deal.move', {'id':d['id'],'revision':first['deal']['revision'],'stage':'paid'}, M1)
        with self.assertRaises(ValueError):
            self.payment(d, 6001)
        full = self.payment(d, 6000)
        self.assertEqual(full['deal']['stage'], 'paid')
        self.assertEqual(full['deal']['outstanding_kopeks'], 0)
        self.assertEqual(full['deal']['received_kopeks'], 10000)
        self.assertEqual([e['type'] for e in full['deal']['history']].count('payment_recorded'), 2)
        with self.assertRaises(ValueError):
            self.act('deal.update', {'id':d['id'],'revision':full['deal']['revision'],'amount_kopeks':11000})
        unknown = self.deal()
        u = self.payment(unknown, 123)['deal']
        self.assertEqual(u['stage'], 'new')
        self.assertIsNone(u['outstanding_kopeks'])
        for amount in (None, 0, -1, 0.5, True, float('inf'), float('nan')):
            with self.assertRaises(ValueError):
                self.payment(unknown, amount)
        for date in (None, '2026-10-01', '2026-10-01T10:00:00', 'bad'):
            with self.assertRaises(ValueError):
                self.payment(unknown, 5, paid_at=date)
        free = self.deal(amount_kopeks=0, source='free_trial')
        with self.assertRaises(ValueError):
            self.act('deal.move', {'id':free['id'],'revision':0,'stage':'paid'})
        free = self.act('deal.move', {'id':free['id'],'revision':0,'stage':'paid','note':'Бесплатный пробный, подтверждаю нулевую стоимость'})['deal']
        self.assertTrue(free['free_trial'])
        self.assertEqual(free['received_kopeks'], 0)
        zero = self.deal(amount_kopeks=0)
        with self.assertRaises(ValueError):
            self.act('deal.move', {'id':zero['id'],'revision':0,'stage':'paid','note':'не бесплатный пробный'})

    def test_source_sync_canonical_raw_overlay_idempotence_without_legacy_writes(self):
        self.managers()
        google = dict(key='org:TESTONLY-101', identity='org:TESTONLY-101', name='TESTONLY Мебель',
                      origin='google_base', source_status='Клиент', source_fields={'Название':'TESTONLY Мебель','Статус':'Клиент','Примечание':'История без суммы'},
                      source_url='https://docs.google.com/spreadsheets/d/TESTONLY/edit#range=A2',
                      site='https://www.testonly-furniture.example/', phones=['+7 TESTONLY'], emails=[], new_customer=False)
        staged = dict(key='org:TESTONLY-202', name='TESTONLY Другая точка', site='https://testonly-furniture.example/contact',
                      imported_at='2026-10-01T10:00:00Z', origin_job_id='TESTONLY-JOB', stage='qualified', history=[{'type':'TESTONLY old'}], phones=[])
        brand = dict(key='base:TESTONLY-3', name='testonly мебель', origin='google_base', source_status='Лид', source_fields={'Вердикт':'Не терять исходный текст'})
        self.store.db.execute('INSERT INTO leads VALUES (?,?)', ('TESTONLY-lead',json.dumps(staged)))
        self.store.db.commit()
        before = self.store.leads()
        body = [google, staged, brand]
        original = json.loads(json.dumps(body))
        result = self.core.sync_sources(body, OWNER)
        self.assertEqual(result, {'created':1,'updated':0,'duplicates':2})
        c = self.core.snapshot(OWNER)['customers'][0]
        self.assertEqual(c['source_status'], 'Клиент')
        self.assertFalse(c['new_customer'])
        self.assertEqual(len(c['source_records']), 3)
        self.assertEqual(self.core.snapshot(OWNER)['deals'], [])
        repeat = self.core.sync_sources(body, OWNER)
        self.assertEqual(repeat, {'created':0,'updated':0,'duplicates':3})
        self.assertEqual(self.core.snapshot(OWNER)['customers'][0], c)
        edited = self.act('customer.update', {'id':c['id'],'revision':c['revision'],'name':'TESTONLY Локальное имя','notes':'Моя заметка','phone':'Локальный телефон'})['customer']
        changed = {**google, 'name':'TESTONLY Новое исходное имя','phones':['Новый исходный телефон'], 'source_fields':{**google['source_fields'],'Примечание':'Обновлено в источнике'}}
        update = self.core.sync_sources([changed], OWNER)
        self.assertEqual(update, {'created':0,'updated':1,'duplicates':1})
        after = self.core.snapshot(OWNER)['customers'][0]
        self.assertEqual(after['id'], c['id'])
        self.assertEqual(after['name'], edited['name'])
        self.assertEqual(after['phone'], edited['phone'])
        self.assertEqual(after['notes'], edited['notes'])
        self.assertEqual(after['source_fields']['Примечание'], 'Обновлено в источнике')
        self.assertEqual(len(after['source_records']), 3)
        self.assertEqual(body, original)
        self.assertEqual(self.store.leads(), before)
        self.assertEqual(self.core.sync_sources([], OWNER), {'created':0,'updated':0,'duplicates':0})
        with self.assertRaises(PermissionError):
            self.core.sync_sources(body, M1)
        with self.assertRaises(ValueError):
            self.core.sync_sources([{'key':'TESTONLY-new','name':'TESTONLY New'}, {'name':'missing key'}], OWNER)
        self.assertEqual(len(self.core.snapshot(OWNER)['customers']), 1)
        raw = [json.loads(r[0])['raw'] for r in self.store.db.execute('SELECT data FROM crm_sources')]
        self.assertIn(staged, raw)
        self.assertIn(changed, raw)

    def test_expenses_truthful_analytics_scope_unknowns_and_historical_caveat(self):
        from crm_core import CRMConflict
        self.managers()
        empty = self.core.snapshot(OWNER)
        self.assertIsNone(empty['analytics']['conversion']['rate'])
        self.assertEqual(empty['analytics']['conversion']['denominator'], 0)
        self.assertIn('исторические оплаты не загружены', empty['meta']['ledger_note'])
        self.core.sync_sources([dict(key='TESTONLY-old',name='TESTONLY Historical',origin='google_base',source_status='Клиент')], OWNER)
        a = self.deal(amount_kopeks=10000, assigned_to=M1['id'], campaign_id='TESTONLY-A', source='inbound')
        b = self.deal(amount_kopeks=20000, assigned_to=M2['id'], campaign_id='TESTONLY-B')
        self.deal(assigned_to=M1['id'])
        self.payment(a, 2500, paid_at='2026-09-30T23:30:00-02:00')
        self.payment(b, 20000, paid_at='2026-10-02T00:00:00Z')
        ebody = dict(amount_kopeks=3000,incurred_at='2026-10-01T12:00:00Z',kind='ad',campaign_id='TESTONLY-A',operation_key=uuid.uuid4().hex)
        expense = self.act('expense.record', ebody)['expense']
        self.assertEqual(self.act('expense.record', ebody)['expense'], expense)
        with self.assertRaises(CRMConflict):
            self.act('expense.record', {**ebody,'amount_kopeks':3001})
        with self.assertRaises(PermissionError):
            self.act('expense.record', ebody, M1)
        with self.assertRaises(ValueError):
            self.act('expense.record', {**ebody,'kind':'invented','operation_key':uuid.uuid4().hex})
        with self.assertRaises(KeyError):
            self.act('expense.record', {**ebody,'deal_id':'missing','operation_key':uuid.uuid4().hex})
        owner = self.core.snapshot(OWNER)['analytics']
        one = self.core.snapshot(M1)['analytics']
        two = self.core.snapshot(M2)['analytics']
        self.assertEqual(owner['received_kopeks'], 22500)
        self.assertEqual(one['received_kopeks'], 2500)
        self.assertEqual(two['received_kopeks'], 20000)
        self.assertEqual(owner['outstanding_kopeks'], 7500)
        self.assertEqual(owner['unknown_priced_deals'], 1)
        self.assertEqual(owner['expenses_kopeks'], 3000)
        self.assertNotIn('expenses_kopeks', one)
        self.assertEqual(one['stage_counts']['paid'], 0)
        self.assertEqual(two['stage_counts']['paid'], 1)
        self.assertEqual(owner['counts']['historical_contacts'], 1)
        self.assertEqual(one['counts']['historical_contacts'], 0)
        self.assertEqual(owner['conversion']['numerator'], 1)
        self.assertEqual(owner['conversion']['denominator'], 3)
        self.assertEqual(one['sales_series'], [{'date':'2026-10-01','received_kopeks':2500,'payment_count':1}])
        self.assertEqual([r['employee_id'] for r in one['employee_totals']], [M1['id']])
        self.assertEqual([r['campaign_id'] for r in one['campaign_metrics']], ['TESTONLY-A'])
        self.assertIsNone(owner['campaign_metrics'][0]['romi'])
        self.assertIsNone(owner['campaign_metrics'][0]['profit_kopeks'])
        self.assertTrue(owner['data_gaps'])
        self.assertEqual(sum(owner['stage_counts'].values()), owner['counts']['deals'])
        json.dumps(self.core.snapshot(OWNER), allow_nan=False)

    def test_document_context_event_restart_persistence_and_mutex(self):
        from crm_core import Core
        self.managers()
        c = self.customer(notes='Секрет не должен утечь')
        d = self.deal(c, amount_kopeks=5000, assigned_to=M1['id'])
        ctx = self.core.document_context(M1, d['id'])
        self.assertEqual(set(ctx), {'customer', 'deal', 'employee'})
        self.assertEqual(ctx['employee']['id'], M1['id'])
        self.assertEqual(ctx['deal']['amount_kopeks'], 5000)
        self.assertNotIn('notes', ctx['customer'])
        self.assertNotIn('source_fields', ctx['customer'])
        self.assertIn('notes', self.core.document_context(OWNER, d['id'])['customer'])
        with self.assertRaises(PermissionError):
            self.core.document_context(M2, d['id'])
        with self.assertRaises(KeyError):
            self.core.document_context(OWNER, 'missing')
        self.core.record_event(OWNER, d['id'], 'document_generated', {'document_id':'TESTONLY-doc'})
        history = self.core.snapshot(M1)['deals'][0]['history']
        self.assertEqual(history[-1]['type'], 'document_generated')
        self.assertEqual(history[-1]['data'], {'document_id':'TESTONLY-doc'})
        self.assertNotIn('owner_id', history[-1])
        with self.assertRaises(ValueError):
            self.core.record_event(OWNER, d['id'], 5, {})
        with self.assertRaises(ValueError):
            self.core.record_event(OWNER, d['id'], 'x', {'nan':float('nan')})
        self.core.record_event(OWNER, c['id'], 'note', {}, 'customer')
        restarted = Core(self.store)
        snapshot = restarted.snapshot(OWNER)
        self.assertEqual([x['id'] for x in snapshot['deals']], [d['id']])
        self.assertEqual(snapshot['analytics']['received_kopeks'], 0)
        self.assertEqual(len(snapshot['customers'][0]['history']), 1)
        self.assertEqual(self.store.jobs(), [])
        with self.assertRaises(ValueError):
            self.act('customer.update', {'id':c['id'],'revision':snapshot['customers'][0]['revision'],'actor':OWNER})

if __name__ == '__main__':
    unittest.main()
