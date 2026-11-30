"""Coordinated source-access check, never concurrent with searches or login."""
import tempfile
import threading
import unittest
from google_maps_auth import GoogleMapsAuthService, GoogleMapsAuthBusy

URL='https://www.google.com/maps/search/TESTONLY/?hl=ru'

class SourceAccess(unittest.TestCase):
    def test_checked_account_and_limited_source_are_separate_facts(self):
        with tempfile.TemporaryDirectory() as folder:
            closed=[]
            class Browser:
                def signed_in(self):return True
                def source_access(self,url):
                    self_test.assertEqual(url,URL)
                    return {'limited':True,'sign_in_requested':False,'notice':'TESTONLY public limitation'}
                def close(self):closed.append(True)
            self_test=self;service=GoogleMapsAuthService(folder)
            service._source_probe_factory=lambda _:Browser()
            result=service.check_source(URL)
            self.assertTrue(result['connected'])
            self.assertEqual(result['source_access'],'limited')
            self.assertEqual(result['source_notice'],'TESTONLY public limitation')
            self.assertEqual(closed,[True])
            self.assertEqual(service.status()['source_access'],'limited')
            service.close()

    def test_search_busy_refuses_without_profile_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            service=GoogleMapsAuthService(folder,search_busy=lambda:True)
            service._source_probe_factory=lambda _:self.fail('Must not launch')
            with self.assertRaises(GoogleMapsAuthBusy):service.check_source(URL)
            service.close()

    def test_failure_closes_profile_and_does_not_claim_full_access(self):
        with tempfile.TemporaryDirectory() as folder:
            closed=[]
            class Browser:
                def signed_in(self):return True
                def source_access(self,url):raise RuntimeError('SECRET_TESTONLY')
                def close(self):closed.append(True)
            service=GoogleMapsAuthService(folder);service._source_probe_factory=lambda _:Browser()
            result=service.check_source(URL)
            self.assertEqual(result['source_access'],'unavailable')
            self.assertNotIn('SECRET_TESTONLY',str(result))
            self.assertEqual(closed,[True]);service.close()

    def test_only_google_public_maps_url_is_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            service=GoogleMapsAuthService(folder);service._source_probe_factory=lambda _:self.fail('Bad URL')
            for url in ['http://127.0.0.1/','https://evil.test/maps/search/x','https://www.google.com/accounts','https://user@www.google.com/maps/']:
                with self.assertRaises(ValueError):service.check_source(url)
            service.close()

class SourceAccessHTTP(unittest.TestCase):
    import test_server as _fixture
    setUp=_fixture.HTTPTests.setUp
    stop=_fixture.HTTPTests.stop
    request=_fixture.HTTPTests.request

    def test_guarded_check_uses_saved_google_settings_not_client_url(self):
        job=self.store.create({'kind':'google_maps','settings':{'city':'Москва','limit':10}})
        self.store.update(job['id'],{'status':'completed'})
        calls=[]
        class Browser:
            def signed_in(self):return True
            def source_access(self,url):
                calls.append(url)
                return {'limited':True,'notice':'TESTONLY public limitation','sign_in_requested':False}
            def close(self):pass
        self.manager.google_maps_auth._source_probe_factory=lambda _:Browser()
        self.manager.google_maps_auth._profile_busy=lambda _:False
        path='/api/google-maps/auth/check-source'
        self.assertEqual(self.request(path)[0],405)
        self.assertEqual(self.request(path,'POST',{'job_id':job['id'],'url':'https://evil.test'})[0],400)
        self.assertEqual(calls,[])
        status,data,_=self.request(path,'POST',{'job_id':job['id']})
        self.assertEqual(status,200,data)
        self.assertEqual(data['source_access'],'limited')
        self.assertEqual(data['source_notice'],'TESTONLY public limitation')
        self.assertEqual(len(calls),1)
        self.assertTrue(calls[0].startswith('https://www.google.com/maps/search/'))
        self.assertIn('health',data)
        self.assertEqual(self.request('/api/google-maps/auth/status')[1]['source_access'],'limited')
        self.assertEqual(self.request(path,'POST',{'job_id':job['id']},headers={'Origin':''})[0],403)

if __name__=='__main__':unittest.main()
