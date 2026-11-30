"""TESTONLY resume HTTP/manager boundaries; no source network or production writes."""
import copy,io,json,sys,tempfile,threading,time,types,unittest
from pathlib import Path
from unittest.mock import patch
import server
from test_selected_exports_http import Connection
A='a'*32

class ResumeHTTP(unittest.TestCase):
    def request(self,body,protected=True,jid=A):
        calls=[]
        def resume(jid):calls.append(jid);return {'id':jid,'status':'running','results':[{'key':'org:123'}]}
        data=json.dumps(body).encode();headers='Host: 127.0.0.1:8766\r\nContent-Type: application/json\r\nContent-Length: '+str(len(data))+'\r\n'
        if protected:headers+='Origin: http://127.0.0.1:8766\r\nX-Repustar-Request: 1\r\n'
        conn=Connection(('POST /api/jobs/'+jid+'/resume HTTP/1.1\r\n'+headers+'\r\n').encode()+data)
        manager=types.SimpleNamespace(store=object(),resume=resume)
        router=types.SimpleNamespace(dispatch=lambda handler,write:False)
        server.Handler(conn,('127.0.0.1',1),types.SimpleNamespace(server_port=8766,manager=manager,crm=router))
        head,payload=conn.output.getvalue().split(b'\r\n\r\n',1)
        return int(head.split()[1]),json.loads(payload),calls
    def test_protected_empty_resume_routes_exact_saved_job(self):
        status,body,calls=self.request({})
        self.assertEqual(status,200)
        self.assertEqual(calls,[A]);self.assertEqual(body['id'],A)
    def test_resume_never_accepts_client_checkpoint_or_unprotected_write(self):
        self.assertEqual(self.request({},False)[0],403)
        status,_,calls=self.request({'checkpoint':{'results':[{'key':'fake'}]}})
        self.assertEqual(status,400);self.assertEqual(calls,[])
        self.assertEqual(self.request({},jid='invalid')[0],404)

class ResumeManager(unittest.TestCase):
    def test_resume_preserves_same_job_results_and_creates_only_one_worker(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-resume-') as tmp:
            store=server.Store(Path(tmp));manager=server.Manager(store)
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','ranges_mode':True,'until_target':True,'limit':10}})
            rows=[{'key':'org:'+str(100+i),'name':'TESTONLY '+str(i),'preparation_status':'ready'} for i in range(6)]
            store.update(job['id'],{'status':'partial','finished_at':'TESTONLY-finished','results':rows,'summary':{'reason':'collection_budget'},'progress':{'elapsed_seconds':490,'accepted':6}})
            bootstrap_calls=[]
            def bootstrap(saved,path):
                bootstrap_calls.append((copy.deepcopy(saved),str(path)))
                self.assertEqual(saved['results'],rows)
                self.assertTrue(saved['settings']['finish_target'])
                return {'version':1,'TESTONLY':'trusted server checkpoint','results':copy.deepcopy(rows)}
            try:
                fake=types.SimpleNamespace(bootstrap_reader_resume=bootstrap)
                with patch.dict(sys.modules,{'search_checkpoint':fake}),patch('server.threading.Thread') as worker:
                    worker.return_value.is_alive.return_value=False
                    resumed=manager.resume(job['id'])
                    self.assertEqual(resumed['id'],job['id']);self.assertEqual(resumed['results'],rows)
                    self.assertEqual(resumed['status'],'running');self.assertIsNone(resumed['finished_at'])
                    self.assertEqual(len(store.jobs()),1)
                    self.assertEqual(resumed['elapsed_before_resume'],490)
                    self.assertEqual(resumed['created_at'],job['created_at'])
                    self.assertNotIn('checkpoint',resumed)
                    self.assertEqual(store.get_checkpoint(job['id'])['TESTONLY'],'trusted server checkpoint')
                    worker.return_value.start.assert_called_once()
                    self.assertEqual(len(bootstrap_calls),1)
                    with self.assertRaises(server.Conflict):manager.resume(job['id'])
            finally:manager.close();store.close()

    def test_failed_bootstrap_leaves_history_unchanged(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-resume-corrupt-') as tmp:
            store=server.Store(Path(tmp));manager=server.Manager(store)
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','ranges_mode':True,'until_target':True}})
            store.update(job['id'],{'status':'interrupted','summary':{'reason':'process_restart'}})
            before=store.get(job['id'])
            fake=types.SimpleNamespace(bootstrap_reader_resume=lambda *args:(_ for _ in ()).throw(ValueError('corrupt checkpoint')))
            try:
                with patch.dict(sys.modules,{'search_checkpoint':fake}),self.assertRaises(ValueError):manager.resume(job['id'])
                self.assertEqual(store.get(job['id']),before)
            finally:manager.close();store.close()

class ResumeRunner(unittest.TestCase):
    def test_checkpoint_and_long_collection_preserve_elapsed_without_phone_probes(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-resume-runner-') as tmp:
            store=server.Store(Path(tmp));job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','budget_seconds':60,'ranges_mode':True,'until_target':True}})
            checkpoint={'TESTONLY':'checkpoint'}
            job=store.update(job['id'],{'settings':job['settings']|{'finish_target':True},'checkpoint':checkpoint,'elapsed_before_resume':490,'progress':{'elapsed_seconds':490}})
            calls=[]
            class Reader:
                def run(self,settings,emit,cancel,*,resume=None):
                    self_test.assertEqual(resume,checkpoint)
                    calls.append('reader')
                    return {'status':'completed','results':[{'key':'org:123'}],'progress':{'elapsed_seconds':1205,'preparation_elapsed_seconds':5,'reviewed':100},'summary':{'reason':'limit_reached','collection':{'enabled':True}},'errors':[],'checkpoint':checkpoint}
            self_test=self
            def enrich(store_arg,jid,result,event,deadline,**kwargs):
                calls.append('forbidden_registration')
                raise AssertionError('Account probing was removed by the user')
            manager=server.Manager(store,reader_factory=lambda path:Reader())
            try:
                with patch.dict(sys.modules,{'lead_registration':types.SimpleNamespace(enrich_registration=enrich)}):manager._run(job,threading.Event())
                saved=store.get(job['id'])
                self.assertEqual(saved['status'],'completed')
                self.assertEqual(calls,['reader'])
                self.assertGreaterEqual(saved['progress']['elapsed_seconds'],1205)
            finally:manager.close();store.close()

class ResumeExport(unittest.TestCase):
    def test_export_keeps_target_policy_not_private_frontier(self):
        from exports import export_job
        payload,_,_=export_job({'id':A,'settings':{'finish_target':True},'resumed_at':'2026-10-23T00:00:00Z','elapsed_before_resume':490,'progress':{'collection_elapsed_seconds':1200,'preparation_elapsed_seconds':3},'checkpoint':{'private':'TESTONLY-frontier-secret'},'results':[]},'json')
        saved=json.loads(payload)
        self.assertIs(saved.get('settings',{}).get('finish_target'),True)
        self.assertEqual(saved['resumed_at'],'2026-10-23T00:00:00Z')
        self.assertEqual(saved['progress']['preparation_elapsed_seconds'],3)
        self.assertNotIn('checkpoint',saved)
        self.assertNotIn('TESTONLY-frontier-secret',payload.decode())

if __name__=='__main__':unittest.main()
