"""End-to-end lead API on the actual guarded Handler, isolated SQLite only."""
import unittest
import http.client
from test_server import HTTPTests


class LeadPanelHTTP(unittest.TestCase):
    setUp=HTTPTests.setUp
    stop=HTTPTests.stop
    request=HTTPTests.request

    def test_selected_import_patch_query_readback_preserves_source_job(self):
        job=self.store.create({'kind':'google_maps','settings':{'city':'Москва','limit':1}})
        row=dict(key='google:100',source='google',name='TESTONLY Company',address='Москва, Тестовая, 1',
                 categories=['Мебель'],emails=['owner@example.test'],telegram=['https://t.me/testonly'],
                 whatsapp=[],phones=[],maps_url='https://www.google.com/maps?cid=100',rating=4,reviews=12)
        job=self.store.update(job['id'],{'status':'completed','results':[row]})
        status,data,_=self.request('/api/lead-workspace/import','POST',{'job_id':job['id'],'keys':[row['key']]})
        self.assertEqual(status,200,data);lid=data['lead_ids'][0]
        status,lead,_=self.request('/api/lead-workspace/leads/'+lid)
        self.assertEqual(status,200,lead);self.assertEqual(lead['facts'],row)
        status,updated,_=self.request('/api/lead-workspace/leads/'+lid,'PATCH',{'revision':lead['revision'],'changes':{'priority':2,'notes':'TESTONLY saved'}})
        self.assertEqual(status,200,updated)
        self.assertEqual(self.request('/api/lead-workspace/leads/'+lid)[1]['notes'],'TESTONLY saved')
        status,data,_=self.request('/api/lead-workspace/leads?channels=email&sort=name&direction=asc')
        self.assertEqual(status,200,data);self.assertEqual(data['total'],1)
        self.assertEqual(self.store.get(job['id']),job)
        self.assertEqual(self.store.leads(),[])

    def test_patch_is_guarded_and_cannot_fall_through_to_search_post(self):
        before=self.store.jobs()
        self.assertEqual(self.request('/api/jobs','PATCH',{'kind':'maps','settings':{'city':'Москва'}})[0],405)
        self.assertEqual(self.store.jobs(),before)
        self.assertEqual(self.request('/api/lead-workspace/leads/'+'a'*36,'PATCH',{},headers={'Origin':''})[0],403)
        self.assertEqual(self.request('/api/lead-workspace/messages','POST',{'text':'forged'})[0],404)

    def test_bound_callbacks_are_lazy_scoped_and_selected(self):
        import types
        calls=[]
        account_id='a'*32
        class Readers:
            def resolve(self,provider,ident,endpoint):
                calls.append(('resolve',provider,ident,endpoint))
                return dict(provider=provider,account_id=ident,endpoint=endpoint,peer_id='telegram:123:user:999',self_id='123')
            def read(self,binding):
                calls.append(('read',binding['peer_id']))
                return {'messages':[],'coverage':{'complete':False}}
        self.http._lead_readers=Readers()
        self.http._accounts=types.SimpleNamespace(accounts=lambda p:[dict(id=account_id,provider=p,label='TESTONLY Account',phase='connected',identity_verified=True,session_saved=True,configured=True,method='manual')],cancel=lambda:None)
        job=self.store.create({'kind':'google_maps','settings':{'city':'Москва','limit':1}})
        job=self.store.update(job['id'],{'status':'completed','results':[dict(key='google:100',name='TESTONLY',telegram=['https://t.me/testonly'])]})
        status,data,_=self.request('/api/lead-workspace/import','POST',{'job_id':job['id'],'keys':['google:100']})
        self.assertEqual(status,200,data);lid=data['lead_ids'][0]
        status,data,_=self.request('/api/lead-workspace/accounts');self.assertEqual(status,200,data)
        choices=data.get('items',data.get('accounts',[]))
        self.assertEqual(len(choices),3);self.assertFalse(next(x for x in choices if x['provider']=='whatsapp')['read_available'])
        self.assertEqual(calls,[])
        base='/api/lead-workspace/leads/'+lid
        body={'provider':'telegram','account_id':account_id,'endpoint':'https://t.me/testonly','approved':True}
        self.assertEqual(self.request(base+'/bind','POST',body|{'endpoint':'https://t.me/foreign'})[0],400)
        self.assertEqual(calls,[])
        status,bound,_=self.request(base+'/bind','POST',body);self.assertEqual(status,200,bound)
        self.assertEqual(self.request(base+'/sync','POST',{'thread_id':bound['thread_id']})[0],200)
        self.assertEqual([x[0] for x in calls],['resolve','read'])

    def test_explicit_assets_and_get_have_no_provider_side_effects(self):
        self.assertEqual(self.request('/api/lead-workspace/leads')[1]['items'],[])
        self.assertIsNone(self.http._accounts)
        self.assertTrue(callable(self.http.lead_workspace_api.sync_thread))
        self.assertIsNone(self.http._lead_readers)
        for path,mime in [('/leads-workspace.js','text/javascript'),('/leads-workspace.css','text/css')]:
            conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=3)
            conn.request('GET',path);response=conn.getresponse();body=response.read();conn.close()
            self.assertEqual(response.status,200);self.assertTrue(response.getheader('Content-Type').startswith(mime));self.assertTrue(body)


if __name__=='__main__':unittest.main()
