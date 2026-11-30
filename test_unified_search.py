"""TESTONLY: search import materializes CRM without changing scope guards."""
import tempfile,threading,json,unittest
from urllib.request import Request,urlopen
from server import Store,Manager,make_server
class UnifiedSearch(unittest.TestCase):
 def test_search_frame_and_trusted_import_share_customer_store(self):
  with tempfile.TemporaryDirectory() as td:
   store=Store(td);manager=Manager(store);http=make_server(manager,0);thread=threading.Thread(target=http.serve_forever);thread.start();base='http://127.0.0.1:'+str(http.server_port)
   def api(path,body=None):
    request=Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json','Origin':base,'X-Repustar-Request':'1'})
    with urlopen(request,timeout=8) as r:return json.load(r)
   try:
    job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
    record={'key':'org:1122334455','name':'TESTONLY unified','city':'Москва','maps_url':'https://yandex.ru/maps/org/testonly/1122334455/','phones':[],'emails':[],'evidence':[],'rating':4.1}
    store.update(job['id'],{'status':'completed','results':[record]})
    result=api('/api/import',{'job_id':job['id'],'keys':[record['key']]})
    self.assertEqual(result['imported'],1)
    self.assertEqual(len(api('/api/crm/workspace')['customers']),1,'Search import is not integrated with CRM')
    api('/api/import',{'job_id':job['id'],'keys':[record['key']]})
    self.assertEqual(len(api('/api/crm/workspace')['customers']),1)
    with urlopen(base+'/search',timeout=8) as r:self.assertEqual(r.status,200);self.assertIn("frame-ancestors 'self'",r.headers['Content-Security-Policy'])
    with urlopen(base+'/crm',timeout=8) as r:self.assertIn("frame-ancestors 'none'",r.headers['Content-Security-Policy'])
   finally:http.shutdown();http.server_close();thread.join();manager.close();store.close()
if __name__=='__main__':unittest.main()
