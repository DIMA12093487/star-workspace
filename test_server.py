"""TESTONLY isolated workspaces; no fixture in production runtime."""
import unittest
import tempfile
import threading
import time
from pathlib import Path
import server
import maps_reader as m

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store=server.Store(Path(self.tmp.name)); self.addCleanup(self.store.close)
    def test_disk_restart_retains_imports_and_marks_only_active_job_interrupted(self):
        path=Path(self.tmp.name)/'restart-testonly'
        first=server.Store(path)
        j=first.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        reader=m.Reader(fetch=lambda u:json.dumps([__import__('test_maps_reader').row()]),sheets=lambda:set())
        result=reader.run(j['settings'],lambda x:None,threading.Event())
        first.update(j['id'],result); first.import_leads({'job_id':j['id'],'keys':['org:101']})
        active=first.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}}); first.close()
        restarted=server.Store(path)
        try:
            self.assertEqual(restarted.get(active['id'])['status'],'interrupted')
            self.assertEqual(restarted.get(j['id'])['status'],'partial')
            self.assertEqual(restarted.leads()[0]['origin_job_id'],j['id'])
        finally: restarted.close()
    def test_late_cancel_update_cannot_reopen_terminal_job(self):
        j=self.store.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        self.store.update(j['id'],{'status':'completed'})
        self.assertEqual(self.store.update(j['id'],{'status':'stopping'})['status'],'completed')
    def test_live_workspace_cannot_be_reopened_or_interrupted_by_second_process(self):
        j=self.store.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        with self.assertRaises(server.Conflict):
            second=server.Store(self.tmp.name)
            second.close()
        self.assertEqual(self.store.get(j['id'])['status'],'running')
    def test_maps_only_persisted_and_restart_interrupted(self):
        for body in ({'kind':'tg','settings':{'query':'x','city':'Москва'}},{'kind':'maps','settings':{}},{'kind':'maps','settings':{'query':'x','city':'Москва'},'path':'evil'}):
            with self.assertRaises(ValueError): self.store.create(body)
        j=self.store.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        self.assertEqual(j['status'],'running'); self.assertEqual(j['summary']['shortfall'],10)
        with self.assertRaises(server.Conflict): self.store.create({'kind':'maps','settings':{'query':'x','city':'Москва'}})
        self.store.recover()
        self.assertEqual(self.store.get(j['id'])['status'],'interrupted')
        self.assertEqual(self.store.jobs()[0]['id'],j['id'])
    def test_import_atomic_trusted_idempotent_domain_dedup(self):
        from test_maps_reader import row
        r=m.Reader(fetch=lambda u:__import__('json').dumps([row(),row('102')|{'title':'TESTONLY Other'}]),sheets=lambda:set())
        j=self.store.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        result=r.run(j['settings'],lambda x:None,threading.Event()); self.store.update(j['id'],result)
        keys=[c['key'] for c in result['results']]
        for selection in ([],['org:FAKE'],[keys[0],'org:FAKE'],[1],['../x']):
            with self.assertRaises(ValueError): self.store.import_leads({'job_id':j['id'],'keys':selection})
            self.assertEqual(self.store.leads(),[])
        with self.assertRaises(ValueError): self.store.import_leads({'job_id':j['id'],'keys':keys,'name':'FORGED'})
        got=self.store.import_leads({'job_id':j['id'],'keys':[keys[0]]})
        self.assertEqual(got['imported'],1); self.assertEqual(got['leads'][0]['name'],'TESTONLY Цветы')
        self.assertEqual(got['leads'][0]['stage'],'new')
        self.assertEqual(self.store.import_leads({'job_id':j['id'],'keys':[keys[0]]})['duplicates'],1)
        self.assertEqual(len(self.store.leads()),1)
        self.store.update(j['id'],{'results':[result['results'][1]|{'site':'https://testonly.example/'},result['results'][0]|{'site':'https://testonly.example/'}]})
        # Source identity catches the old org; importing the other org is atomic.
        self.assertEqual(self.store.import_leads({'job_id':j['id'],'keys':keys})['imported'],1)
        third=result['results'][1]|{'key':'org:103','maps_url':'https://yandex.ru/maps/org/103/','name':'TESTONLY third','site':'https://testonly.example/another'}
        self.store.update(j['id'],{'results':[third]})
        self.assertEqual(self.store.import_leads({'job_id':j['id'],'keys':['org:103']})['duplicates'],1)
    def test_worker_cancel_visible_then_bounded_finish(self):
        entered=threading.Event(); release=threading.Event()
        def sheets(): entered.set(); release.wait(2); return set()
        manager=server.Manager(self.store,reader_factory=lambda path:m.Reader(sheets=sheets,fetch=lambda u:'{"total":0}'))
        self.addCleanup(manager.close)
        j=manager.start({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        self.assertTrue(entered.wait(2)); self.assertEqual(manager.cancel(j['id'])['status'],'stopping')
        release.set(); manager.join()
        self.assertEqual(self.store.get(j['id'])['status'],'cancelled')

import http.client
import json

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store=server.Store(Path(self.tmp.name)); self.addCleanup(self.store.close)
        self.manager=server.Manager(self.store,reader_factory=lambda path:m.Reader(sheets=lambda:set(),fetch=lambda u:json.dumps([__import__('test_maps_reader').row()])))
        self.addCleanup(self.manager.close)
        self.http=server.make_server(self.manager,port=0)
        self.thread=threading.Thread(target=self.http.serve_forever); self.thread.start()
        self.addCleanup(self.stop)
        self.origin='http://127.0.0.1:'+str(self.http.server_port)
    def stop(self):
        self.http.shutdown(); self.http.server_close(); self.thread.join(3)
    def request(self,path,method='GET',body=None,headers=None,raw=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=3)
        h={'Origin':self.origin,'X-Repustar-Request':'1','Content-Type':'application/json'}
        h.update(headers or {})
        conn.request(method,path,body=raw if raw is not None else (json.dumps(body).encode() if body is not None else None),headers=h)
        response=conn.getresponse(); data=response.read(); status=response.status; hs=dict(response.getheaders()); conn.close()
        return status,json.loads(data),hs
    def test_real_http_guards_and_allowlist(self):
        self.assertEqual(self.request('/api/jobs')[0],200)
        for path in ('/../server.py','/.runtime/workspace.sqlite3','/API_CONTRACT.md','/api/execute','/api/jobs?path=evil'):
            self.assertEqual(self.request(path)[0],404)
        self.assertEqual(self.request('/api/jobs',headers={'Host':'evil.test'})[0],403)
        payload={'kind':'maps','settings':{'query':'цветы','city':'Москва'}}
        for headers in ({'Origin':'https://evil.test'},{'Origin':''},{'X-Repustar-Request':''},{'Content-Type':'text/plain'},{'Host':'localhost:'+str(self.http.server_port)}):
            self.assertIn(self.request('/api/jobs','POST',payload,headers)[0],(403,415))
        self.assertEqual(self.request('/api/jobs','POST',raw=b'x'*65537)[0],413)
        for raw in (b'[]',b'null',b'{',b'{"kind":"maps","kind":"tg","settings":{}}',b'{"kind":"maps","settings":{"query":"x","city":"x","rating_min":NaN}}'):
            self.assertEqual(self.request('/api/jobs','POST',raw=raw)[0],400)
        self.assertEqual(self.request('/api/jobs','POST',{'kind':'tg','settings':{}})[0],400)
        self.assertNotIn('Access-Control-Allow-Origin',self.request('/api/jobs')[2])
        self.assertEqual(self.store.jobs(),[])
    def test_fixed_static_routes_are_served_without_filesystem_access(self):
        for path,mime in (('/', 'text/html'),('/app.js','text/javascript'),('/style.css','text/css')):
            conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=3)
            conn.request('GET',path); response=conn.getresponse(); content=response.read(); conn.close()
            self.assertEqual(response.status,200); self.assertTrue(response.getheader('Content-Type').startswith(mime)); self.assertGreater(len(content),100)
            self.assertIn("frame-ancestors 'none'",response.getheader('Content-Security-Policy'))
    def test_unsupported_method_returns_json_not_default_html(self):
        status,data,_=self.request('/api/jobs',method='PATCH')
        self.assertEqual(status,405); self.assertIn('error',data)
    def test_real_http_search_select_import_roundtrip(self):
        status,j,_=self.request('/api/jobs','POST',{'kind':'maps','settings':{'query':'цветы','city':'Москва','limit':1}})
        self.assertEqual(status,201); self.manager.join()
        status,found,_=self.request('/api/jobs/'+j['id']); self.assertEqual(status,200)
        self.assertEqual(found['status'],'completed'); key=found['results'][0]['key']
        status,result,_=self.request('/api/import','POST',{'job_id':j['id'],'keys':[key]})
        self.assertEqual(status,200); self.assertEqual(result['imported'],1)
        self.assertEqual(self.request('/api/leads')[1][0]['origin_job_id'],j['id'])
        self.assertEqual(self.request('/api/import','POST',{'job_id':j['id'],'keys':[key]})[1]['duplicates'],1)
        self.assertEqual(self.request('/api/jobs/'+'0'*32)[0],404)
        self.assertEqual(self.request('/api/jobs/'+j['id']+'/cancel','POST',{'evil':1})[0],400)
        self.assertEqual(self.request('/api/jobs/'+j['id']+'/cancel','POST',{})[1]['status'],'completed')

if __name__=='__main__': unittest.main()
