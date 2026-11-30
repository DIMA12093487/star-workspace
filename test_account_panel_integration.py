"""Account UI/server integration, isolated slot storage and fake providers."""
import json
import unittest
import test_account_multi_http as fixture

class AccountPanelRoutes(unittest.TestCase):
    setUp=fixture.MultiRoutes.setUp
    request=fixture.MultiRoutes.request

    def create(self,provider='telegram'):
        base='/api/account-connections/'+provider+'/accounts'
        code,raw,_=self.request(base,'POST',{'label':'TESTONLY Work'})
        self.assertEqual(code,201)
        return base,json.loads(raw)

    def test_label_update_is_revision_guarded_and_persisted(self):
        base,row=self.create();path=base+'/'+row['id']+'/label'
        code,raw,_=self.request(path,'POST',{'label':'TESTONLY Updated','revision':0})
        self.assertEqual(code,200,raw);updated=json.loads(raw)
        self.assertEqual(updated['revision'],1);self.assertEqual(updated['label'],'TESTONLY Updated')
        self.assertEqual(self.request(path,'POST',{'label':'Stale','revision':0})[0],409)
        self.assertEqual(json.loads(self.request(base)[1])['accounts'][0]['label'],'TESTONLY Updated')
        self.assertEqual(self.request(path,'POST',{'label':'X','revision':1,'password':'FORBIDDEN'})[0],400)
        self.assertEqual(self.services[row['id']].calls,[])

    def test_recheck_is_email_only_explicit_empty_action(self):
        base,row=self.create('email');svc=self.services[row['id']]
        svc.status=lambda:dict(phase='disconnected',method='manual',configured=True,session_saved=True)
        svc.recheck=lambda:svc.calls.append(('recheck',))
        path=base+'/'+row['id']+'/recheck'
        self.assertEqual(self.request(path)[0],405)
        self.assertEqual(self.request(path,'POST',{'host':'evil.test'})[0],400)
        self.assertEqual(self.request(path,'POST',{})[0],200)
        self.assertEqual(svc.calls,[('recheck',)])
        tg,other=self.create()
        self.assertEqual(self.request(tg+'/'+other['id']+'/recheck','POST',{})[0],400)

    def test_cached_own_photo_is_served_without_faking_current_identity(self):
        from account_registry import AccountRegistry
        base,row=self.create();ident=row['id'];svc=self.services[ident]
        svc.status=lambda:dict(phase='connected',name='TESTONLY Owner',identity_verified=True,
                              avatar_kind='provider_photo',last_observed=1000,last_verified=1000,session_saved=True)
        self.registry.snapshot('telegram',ident)
        class Disconnected(fixture.FakeService):
            def status(self):return dict(phase='disconnected',identity_verified=False)
            def avatar(self):return None
        self.fake.account_registry=AccountRegistry(self.temp.name,factory=lambda *args:Disconnected(),include_legacy=False)
        code,raw,_=self.request(base+'/'+ident+'/status');restored=json.loads(raw)
        self.assertEqual(code,200);self.assertTrue(restored['stale']);self.assertTrue(restored['restored'])
        self.assertFalse(restored['identity_verified']);self.assertEqual(restored['avatar_kind'],'provider_photo')
        self.assertEqual(restored['name'],'TESTONLY Owner')
        self.assertEqual(self.request(base+'/'+ident+'/avatar')[0],200)
        self.assertFalse(restored['outbound_allowed'])

    def test_metadata_allowlist_does_not_pass_secrets_or_fake_verification(self):
        import server
        result=server.account_connection_response('email',dict(phase='disconnected',method='manual',
            configured=True,session_saved=True,restored=True,stale=True,last_observed=1000,
            revision=2,avatar_kind='provider_photo',avatar_revision='a'*64,
            error_stage='imap_auth',password='SECRET_TESTONLY',config={'password':'SECRET_TESTONLY'},
            identity_verified=True,mailbox_read_available=False),'a'*32)
        self.assertTrue(result['configured']);self.assertEqual(result['revision'],2)
        self.assertEqual(result['error_stage'],'imap_auth')
        self.assertFalse(result['identity_verified']);self.assertNotIn('SECRET_TESTONLY',str(result))

if __name__=='__main__':unittest.main()
