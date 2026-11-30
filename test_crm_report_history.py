"""TESTONLY source history; imported review rows never create fictional receipts."""
import tempfile,unittest,hashlib
from server import Store
from crm_core import Core
from crm_report_history import import_report
OWNER={'id':'local-owner','name':'TESTONLY','role':'owner'}
SID='1384i0lWPjCSEFR1VzZEhJLPRU5eoqd6hKW_ShedX6F0'
def batch(customer,**extra):
 return dict(customer_id=customer,report_id=SID,tab_id=123,tab='Июль',period='2026-07',snapshot_sha256='a'*64,captured_at='2026-10-17T00:00:00+00:00',items=[dict(id=hashlib.sha256(str(i).encode()).hexdigest(),text='TESTONLY review '+str(i),author='TESTONLY',address='TESTONLY',date='01.07',source_row=i+2,review_url='https://yandex.ru/maps/org/123/reviews',visibility=s,checked_at='2026-10-17T00:00:00+00:00') for i,s in enumerate(('visible','hidden'))],**extra)
class ReportHistory(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.core=Core(self.store);self.customer=self.core.execute('customer.create',{'name':'TESTONLY'},OWNER)['customer']
 def tearDown(self):self.store.close();self.tmp.cleanup()
 def test_history_is_scoped_persisted_idempotent_and_not_revenue(self):
  body=batch(self.customer['id']);a=import_report(self.core,body,OWNER);b=import_report(self.core,body,OWNER)
  self.assertEqual(a['deal']['id'],b['deal']['id']);s=Core(self.store).snapshot(OWNER)
  self.assertEqual(len(s['deals']),1);self.assertEqual(s['deals'][0]['stage'],'historical');self.assertEqual(len(s['tasks']),0)
  self.assertEqual(s['analytics']['review_history']['rows'],2);self.assertEqual(s['analytics']['review_history']['hidden'],1)
  self.assertEqual(s['analytics']['conversion']['denominator'],0);self.assertEqual(s['analytics']['received_kopeks'],0);self.assertEqual(s['analytics']['outstanding_kopeks'],0)
 def test_source_crlf_is_preserved_without_changing_the_original_text(self):
  body=batch(self.customer['id']);body['items'][0].update(text='TESTONLY\r\nsource review\r',author='TESTONLY\r',address='TESTONLY\r\naddress',date='01.07\r')
  result=import_report(self.core,body,OWNER)
  self.assertEqual(result['deal']['report_items'][0]['text'],body['items'][0]['text'])
 def test_existing_manual_order_keeps_its_price_title_and_stage(self):
  d=self.core.execute('deal.create',{'customer_id':self.customer['id'],'title':'8 отзывов - Июль','amount_kopeks':800000},OWNER)['deal']
  r=import_report(self.core,batch(self.customer['id'],deal_id=d['id'],revision=d['revision']),OWNER)['deal'];self.assertEqual(r['amount_kopeks'],800000);self.assertEqual(r['title'],d['title']);self.assertEqual(r['stage'],'new');self.assertEqual(len(self.core.snapshot(OWNER)['deals']),1)
 def test_manager_cannot_import_and_invalid_batch_does_not_partially_write(self):
  m={'id':'TESTONLY-m','name':'TESTONLY','role':'manager'};self.core.execute('employee.upsert',dict(m,active=True),OWNER)
  with self.assertRaises(PermissionError):import_report(self.core,batch(self.customer['id']),m)
  bad=batch(self.customer['id']);bad['items'][1]['amount_kopeks']=100
  with self.assertRaises(ValueError):import_report(self.core,bad,OWNER)
  self.assertEqual(len(self.core.snapshot(OWNER)['deals']),0)
if __name__=='__main__':unittest.main()
