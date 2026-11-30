import tempfile,unittest
from server import Store
from crm_core import Core,CRMConflict
from crm_report_history import import_report
from test_crm_report_history import batch
OWNER={'id':'local-owner','name':'TESTONLY','role':'owner'}
class HistoryImport(unittest.TestCase):
 def test_report_history_is_idempotent_and_is_not_new_revenue_or_unpaid_debt(self):
  with tempfile.TemporaryDirectory() as td:
   store=Store(td)
   try:
    core=Core(store);c=core.execute('customer.create',{'name':'TESTONLY'},OWNER)['customer']
    body=batch(c['id'])
    d=import_report(core,body,OWNER)['deal']
    self.assertEqual(d['stage'],'historical')
    repeated=import_report(core,body,OWNER)['deal'];self.assertEqual(repeated['id'],d['id'])
    snap=core.snapshot(OWNER);self.assertEqual(len(snap['deals']),1);self.assertEqual(len(snap['tasks']),0)
    self.assertEqual(snap['analytics']['conversion']['denominator'],0)
    self.assertEqual(snap['analytics']['received_kopeks'],0)
    self.assertEqual(snap['analytics']['outstanding_kopeks'],0)
    self.assertEqual(snap['analytics']['unknown_priced_deals'],0)
    self.assertEqual(Core(store).snapshot(OWNER)['deals'][0]['id'],d['id'])
    with self.assertRaises((ValueError,CRMConflict)):core.execute('deal.move',{'id':d['id'],'revision':d['revision'],'stage':'paid'},OWNER)
   finally:store.close()
if __name__=='__main__':unittest.main()
