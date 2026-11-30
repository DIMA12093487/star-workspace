"""TESTONLY real loopback guards, fake Google provider; never external writes."""
from http.client import HTTPConnection
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
import server

class GoogleExportHTTP(unittest.TestCase):
    def test_explicit_empty_post_is_the_only_export_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=server.Store(Path(tmp));manager=server.Manager(store);http=server.make_server(manager,0);thread=threading.Thread(target=http.serve_forever);thread.start()
            try:
                job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}});store.update(job['id'],{'status':'completed','results':[{'name':'TESTONLY'}]})
                calls=[]
                def export(jid):calls.append(jid);store.get(jid);return {'verified':True,'rows':1,'spreadsheet_id':'TESTONLY_google_sheet_00000000001','spreadsheet_url':'https://docs.google.com/spreadsheets/d/TESTONLY_google_sheet_00000000001/edit','cached':False}
                store.google_exports=SimpleNamespace(export=export)
                origin=f'http://127.0.0.1:{http.server_port}';path='/api/jobs/'+job['id']+'/export/google'
                def request(method,body=None,extra=None):
                    c=HTTPConnection('127.0.0.1',http.server_port,timeout=3);headers={'Origin':origin,'Content-Type':'application/json','X-Repustar-Request':'1'};headers.update(extra or {})
                    c.request(method,path,body=json.dumps(body).encode() if body is not None else None,headers=headers);r=c.getresponse();data=json.loads(r.read());c.close();return r.status,data
                self.assertEqual(request('GET')[0],404)
                self.assertEqual(request('POST',{}, {'Origin':'https://evil.test'})[0],403)
                self.assertEqual(request('POST',{}, {'X-Repustar-Request':''})[0],403)
                self.assertEqual(request('POST',{'spreadsheet_id':'FORGED'})[0],400)
                self.assertEqual(calls,[])
                status,result=request('POST',{});self.assertEqual(status,200);self.assertTrue(result['verified']);self.assertEqual(calls,[job['id']])
            finally:http.shutdown();http.server_close();thread.join(3);manager.close();store.close()

if __name__=='__main__':unittest.main()
