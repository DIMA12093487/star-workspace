import tempfile
import unittest
from pathlib import Path
from test_lead_workspace import job


class HTTPTest(unittest.TestCase):
    def setUp(self):
        from lead_workspace import LeadWorkspace
        from lead_workspace_http import LeadWorkspaceAPI
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.repo=LeadWorkspace(Path(self.tmp.name)/'test.sqlite3')
        self.calls=[]
        def resolve(key):
            self.calls.append(key)
            if key!='job1': raise KeyError(key)
            return job()
        self.api=LeadWorkspaceAPI(self.repo,resolve)

    def test_http_selected_import_update_detail_and_unavailable_sync(self):
        api=self.api
        self.assertEqual(api.handle('GET','/api/lead-workspace/leads')[1]['items'],[])
        self.assertEqual(self.calls,[])
        status,data=api.handle('POST','/api/lead-workspace/import',{'job_id':'job1','keys':['org:1']})
        self.assertEqual(status,200);lead=data['lead_ids'][0]
        self.assertEqual(self.calls,['job1'])
        detail=api.handle('GET','/api/lead-workspace/leads/'+lead)[1]
        self.assertEqual(detail['threads'],[])
        self.assertFalse(detail['outbound_allowed'])
        self.assertEqual(detail['channels']['email'],['hello@example.test'])
        url='/api/lead-workspace/leads/'+lead
        self.assertEqual(api.handle('PATCH',url,{'revision':1,'changes':{'notes':'TESTONLY note'}})[0],200)
        self.assertEqual(api.handle('PATCH',url,{'revision':1,'changes':{'notes':'overwrite'}})[0],409)
        self.assertEqual(api.handle('GET',url)[1]['notes'],'TESTONLY note')
        self.assertEqual(api.handle('POST',url+'/sync',{})[0],503)
        self.assertEqual(api.handle('POST',url+'/send',{})[0],404)
        self.assertEqual(api.handle('POST','/api/lead-workspace/import',{'job_id':'job1','keys':['unknown']})[0],400)
        self.assertEqual(api.handle('GET','/api/lead-workspace/leads/../../private')[0],404)
        self.assertEqual(api.handle('POST','/api/lead-workspace/import',[])[0],400)
        self.assertEqual(api.handle('POST','/api/lead-workspace/legacy',{'queue':[],'blocked':[],'template':'TEST'})[0],200)
        self.assertEqual(len(api.handle('GET','/api/lead-workspace/legacy')[1]['items']),1)

    def test_http_rejects_noninteger_revision_and_nonopaque_thread_id(self):
        lead=self.repo.import_selected(job(),['org:1'])[0]
        url='/api/lead-workspace/leads/'+lead
        for revision in (True,1.0,'1',None):
            with self.subTest(revision=revision):
                self.assertEqual(self.api.handle('PATCH',url,{'revision':revision,'changes':{'notes':'bad'}})[0],400)
        self.api.sync_thread=lambda _:self.fail('Invalid thread ID must not reach provider')
        for tid in ({'path':'private'},['thread'],'../private'):
            with self.subTest(tid=tid):
                self.assertEqual(self.api.handle('POST',url+'/sync',{'thread_id':tid})[0],400)
        self.assertEqual(self.repo.get(lead)['revision'],1)
        self.assertEqual(self.repo.get(lead)['notes'],'')

    def test_legacy_import_keeps_saved_job_identity_and_selection_validation(self):
        from lead_workspace_http import LeadWorkspaceAPI
        source=job();source.pop('kind')
        api=LeadWorkspaceAPI(self.repo,lambda _:source)
        path='/api/lead-workspace/import'
        self.assertEqual(api.handle('POST',path,{'job_id':'other','keys':['org:1']})[0],400)
        for verdict in (False,0,None,'true'):
            source['results'][0]['accepted']=verdict
            self.assertEqual(api.handle('POST',path,{'job_id':'job1','keys':['org:1']})[0],400)
        source['results'][0].pop('accepted')
        for keys in (['missing'],None,'org:1'):
            self.assertEqual(api.handle('POST',path,{'job_id':'job1','keys':keys})[0],400)
        self.assertEqual(self.repo.list(),[])
        code,data=api.handle('POST',path,{'job_id':'job1','keys':['org:1']})
        self.assertEqual(code,200)
        self.assertEqual(api.detail(data['lead_ids'][0])['provider'],'yandex')

    def test_import_resolver_must_return_exact_saved_job(self):
        from lead_workspace_http import LeadWorkspaceAPI
        api=LeadWorkspaceAPI(self.repo,lambda _:job('other-job'))
        self.assertEqual(api.handle('POST','/api/lead-workspace/import',{'job_id':'job1','keys':['org:1']})[0],400)
        self.assertEqual(self.repo.list(),[])
        self.assertEqual(self.api.handle('POST','/api/lead-workspace/messages',{'text':'forged'})[0],404)

    def test_explicit_sync_is_scoped_to_bound_lead_and_get_is_passive(self):
        from lead_workspace_http import LeadWorkspaceAPI
        ids=self.repo.import_selected(job(),['org:1','org:2']);calls=[]
        def reader(binding):
            calls.append(binding)
            return {'messages':[dict(id='1',direction='incoming',timestamp='2026-11-08T11:00:00Z',text='TESTONLY observed')],'coverage':{'complete':False}}
        api=LeadWorkspaceAPI(self.repo,lambda _:job(),sync_thread=reader)
        thread=api.threads.bind(ids[0],'telegram','account1','peer1','https://t.me/testonly',True)
        url='/api/lead-workspace/leads/'+ids[0]
        self.assertEqual(api.handle('GET',url)[0],200);self.assertEqual(calls,[])
        self.assertEqual(api.handle('POST',url+'/sync',{'thread_id':thread,'peer_id':'arbitrary'})[0],400)
        self.assertEqual(api.handle('POST','/api/lead-workspace/leads/'+ids[1]+'/sync',{'thread_id':thread})[0],400)
        self.assertEqual(calls,[])
        self.assertEqual(api.handle('POST',url+'/sync',{'thread_id':thread})[0],200)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]['peer_id'],'peer1')
        self.assertEqual(api.handle('GET',url)[1]['threads'][0]['messages'][0]['text'],'TESTONLY observed')
        self.assertEqual(len(calls),1)

    def test_sync_provider_failure_is_safe_and_preserves_observed_messages(self):
        from lead_workspace_http import LeadWorkspaceAPI
        lead=self.repo.import_selected(job(),['org:1'])[0]
        def failing(_):raise RuntimeError('SECRET TESTONLY provider payload')
        api=LeadWorkspaceAPI(self.repo,lambda _:job(),sync_thread=failing)
        thread=api.threads.bind(lead,'telegram','account1','peer1','https://t.me/testonly',True)
        scope={'lead_id':lead,'provider':'telegram','account_id':'account1','peer_id':'peer1'}
        api.threads.ingest(thread,scope,[dict(id='1',direction='incoming',timestamp='2026-11-08T11:00:00Z',text='retained')],{})
        status,data=api.handle('POST','/api/lead-workspace/leads/'+lead+'/sync',{'thread_id':thread})
        self.assertEqual(status,503);self.assertNotIn('SECRET',str(data))
        retained=api.threads.read(thread)
        self.assertEqual(retained['messages'][0]['text'],'retained')
        self.assertEqual(retained['coverage']['error'],'provider_unavailable')

if __name__=='__main__':unittest.main()
