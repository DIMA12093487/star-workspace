"""TESTONLY named expenses; no changes to live ledger."""
import tempfile,unittest,uuid
from server import Store
from crm_core import Core
OWNER={'id':'local-owner','name':'TESTONLY','role':'owner'}
class NamedExpenses(unittest.TestCase):
 def test_identical_expense_names_are_persisted_and_summed_once(self):
  with tempfile.TemporaryDirectory() as td:
   store=Store(td)
   try:
    core=Core(store);bodies=[]
    for name,amount in [('Сервисы',12500),('Сервисы',7500),('Реклама',5000)]:
     body=dict(name=name,amount_kopeks=amount,incurred_at='2026-10-15T12:00:00+03:00',kind='other',operation_key=str(uuid.uuid4()));bodies.append(body);core.execute('expense.record',body,OWNER)
    core.execute('expense.record',bodies[0],OWNER)
    rows=core.snapshot(OWNER)['analytics']['expense_name_totals'];sums={r['name']:r['amount_kopeks'] for r in rows}
    self.assertEqual(sums,{'Сервисы':12500+7500,'Реклама':5000})
    self.assertEqual(next(r['count'] for r in rows if r['name']=='Сервисы'),2)
    self.assertEqual(Core(store).snapshot(OWNER)['analytics']['expense_name_totals'],rows)
   finally:store.close()
 def test_deal_without_responsible_input_inherits_customer_assignment_for_owner(self):
  with tempfile.TemporaryDirectory() as td:
   store=Store(td)
   try:
    core=Core(store);manager={'id':'TESTONLY-manager','name':'TESTONLY','role':'manager'}
    core.execute('employee.upsert',dict(manager,active=True),OWNER)
    customer=core.execute('customer.create',{'name':'TESTONLY','assigned_to':manager['id']},OWNER)['customer']
    deal=core.execute('deal.create',{'customer_id':customer['id'],'title':'TESTONLY'},OWNER)['deal']
    self.assertEqual(deal['assigned_to'],manager['id'])
    self.assertEqual(core.snapshot(manager)['deals'][0]['id'],deal['id'])
   finally:store.close()
if __name__=='__main__':unittest.main()
