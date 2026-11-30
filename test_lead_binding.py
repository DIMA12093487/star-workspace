"""Offline selected binding boundary tests."""
from test_lead_workspace_http import HTTPTest
from lead_workspace_http import LeadWorkspaceAPI
from test_lead_workspace import job

class BindingTests(HTTPTest):
    def test_explicit_binding_and_passive_sanitized_choices(self):
        lead=self.repo.import_selected(job(),['org:1'])[0]; calls=[]
        def resolve(provider,account_id,endpoint):
            calls.append((provider,account_id,endpoint))
            return dict(provider=provider,account_id=account_id,endpoint=endpoint,peer_id='telegram:7:user:8',self_id='7')
        api=LeadWorkspaceAPI(self.repo,lambda _:job(),resolve_thread=resolve,account_choices=lambda:[dict(provider='telegram',id='account1',label='Рабочий',read_available=True,session_path='SECRET')])
        url='/api/lead-workspace/leads/'+lead
        status,choices=api.handle('GET','/api/lead-workspace/accounts')
        self.assertEqual(status,200);self.assertNotIn('SECRET',str(choices));self.assertEqual(calls,[])
        payload=dict(provider='telegram',account_id='account1',endpoint='https://t.me/testonly',approved=True)
        for bad in [dict(payload,endpoint='https://t.me/unknown'),dict(payload,approved=False),dict(payload,peer_id='forged'),dict(payload,account_id='../private'),dict(payload,provider='whatsapp')]:
            self.assertIn(api.handle('POST',url+'/bind',bad)[0],(400,503))
        self.assertEqual(calls,[])
        status,result=api.handle('POST',url+'/bind',payload)
        self.assertEqual(status,200);self.assertEqual(len(calls),1)
        thread=api.threads.read(result['thread_id'])
        self.assertEqual(thread['peer_id'],'telegram:7:user:8')
        self.assertEqual(thread['messages'],[])
        self.assertEqual(api.handle('GET',url)[1]['threads'][0]['id'],thread['id'])
        self.assertEqual(len(calls),1)

    def test_resolver_failures_and_mismatches_never_persist(self):
        lead=self.repo.import_selected(job(),['org:1'])[0]
        def failed(*args): raise RuntimeError('SECRET session path')
        api=LeadWorkspaceAPI(self.repo,lambda _:job(),resolve_thread=failed)
        payload=dict(provider='telegram',account_id='account1',endpoint='https://t.me/testonly',approved=True)
        status,result=api.handle('POST','/api/lead-workspace/leads/'+lead+'/bind',payload)
        self.assertEqual(status,503);self.assertNotIn('SECRET',str(result))
        api.resolve_thread=lambda *args:dict(provider='telegram',account_id='other',endpoint=payload['endpoint'],peer_id='peer',self_id='7')
        self.assertEqual(api.handle('POST','/api/lead-workspace/leads/'+lead+'/bind',payload)[0],503)
        self.assertEqual(api.threads.for_lead(lead),[])
