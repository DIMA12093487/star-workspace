"""Third-source boundary tests: temporary stores and loopback HTTP only."""
import copy
import json
import threading
import unittest
from unittest.mock import patch
import server
import dgis_reader as d
import exports
import test_google_source_integration as google_fixture
import test_server as http_fixture

SETTINGS=dict(query='мебель',city='Москва',limit=2,ranges_mode=True,until_target=True,finish_target=True)
ROW=dict(key='2gis:12345',source='2gis',firm_id='12345',city_slug='moscow',name='TESTONLY 2GIS',address='Москва, Тестовая, 1',maps_url='https://2gis.ru/moscow/firm/12345',phones=[],emails=[],telegram=[],whatsapp=[],vk=[],categories=[],evidence=[],notes=[],site=None,rating=4.5,reviews=629,ratings_count=841,branches_total=23,branches=None,branches_exact=False,branches_observed_min=1)

class DgisSourceIntegration(unittest.TestCase):
    setUp=google_fixture.GoogleSourceIntegration.setUp
    def create(self):return self.store.create(dict(kind='dgis',settings=SETTINGS))


    def manager(self,reader=None,**kw):
        manager=server.Manager(self.store,reader_factory=lambda p:self.fail('Yandex dispatched'),google_reader_factory=lambda p:self.fail('Google dispatched'),dgis_reader_factory=lambda p:reader,**kw)
        self.addCleanup(manager.close)
        return manager

    def test_dispatch_no_auth_preserves_filters_and_closes_worker_reader(self):
        calls=[]
        class Reader:
            def run(inner,settings,callback,event,resume=None):
                calls.append((settings,threading.get_ident()))
                return dict(status='blocked',results=[],progress={'fetched':1},summary={'reason':'source_blocked'},errors=[{'error':'2GIS: CAPTCHA; требуется ручной доступ'}])
            def close(inner):calls.append(('closed',threading.get_ident()))
        manager=self.manager(Reader()); main=threading.get_ident()
        raw=SETTINGS|dict(phone_required=True,site_enabled=True,site_mode='with')
        with patch.object(manager,'require_google_maps_auth',side_effect=AssertionError('auth forbidden')):
            job=manager.start(dict(kind='dgis',settings=raw));manager.join()
        self.assertTrue(calls[0][0]['phone_required']);self.assertEqual(calls[0][0]['site_mode'],'with')
        self.assertNotEqual(calls[0][1],main);self.assertEqual(calls[1],('closed',calls[0][1]))
        saved=self.store.get(job['id']);self.assertEqual(saved['status'],'blocked');self.assertEqual(saved['summary']['reason'],'source_blocked')
        with self.assertRaises(server.Conflict):manager.resume(job['id'])

    def test_preflight_rejects_unsupported_before_job_and_busy_guard(self):
        manager=self.manager(dgis_profile_busy=lambda p:False)
        for raw in [SETTINGS|{'city':'Казань'},SETTINGS|{'include_moscow_region':True},SETTINGS|{'hide_networks':True},SETTINGS|{'branches_enabled':True,'branches_max':3}]:
            with self.assertRaisesRegex(ValueError,'2ГИС'):manager.start(dict(kind='dgis',settings=raw))
            self.assertEqual(self.store.jobs(),[])
        manager.dgis_profile_busy=lambda p:True
        with self.assertRaises(server.Conflict):manager.start(dict(kind='dgis',settings=SETTINGS))
        self.assertEqual(self.store.jobs(),[])

    def checkpoint(self,job):
        captures=[];event=threading.Event();event.set()
        d.Reader(fetch=lambda url:self.fail('network forbidden')).run(job['settings'],captures.append,event)
        return captures[-1]['checkpoint']

    def test_resume_private_queue_same_job_and_transient_proof(self):
        job=self.create();checkpoint=self.checkpoint(job); calls=[]
        class Reader:
            def run(inner,settings,callback,event,resume=None):
                calls.append(resume)
                return dict(status='completed',results=[ROW],progress={},summary={'reason':'coverage_limit'},errors=[])
        manager=self.manager(Reader())
        for reason,status in [('cancelled','cancelled'),('source_unavailable','failed')]:
            cp=copy.deepcopy(checkpoint);cp.update(reason=reason,source_retryable=reason=='source_unavailable')
            self.store.update(job['id'],dict(status=status,results=[],checkpoint=cp,summary={'reason':reason,'source_retryable':cp['source_retryable']}))
            resumed=manager.resume(job['id']);manager.join()
            self.assertEqual(resumed['id'],job['id']);self.assertEqual(calls[-1],cp)
        self.assertEqual(len(self.store.jobs()),1);self.assertNotIn('checkpoint',self.store.get(job['id']))
        for cp in [None,checkpoint|{'source':'google'},checkpoint|{'settings':{}},checkpoint|{'results':[ROW]}]:
            self.store.update(job['id'],dict(status='cancelled',results=[],checkpoint=cp,summary={'reason':'cancelled'}))
            with self.assertRaises(server.Conflict):manager.resume(job['id'])

    def test_export_retains_provider_metrics_without_private_fields(self):
        job=self.create();saved=self.store.update(job['id'],dict(status='completed',results=[ROW|{'secret':'never'}]))
        result=json.loads(exports.export_job(saved,'json')[0])['results'][0]
        for key in ('firm_id','ratings_count','branches_total'):self.assertEqual(result[key],ROW[key])
        self.assertEqual(result['reviews'],629);self.assertNotIn('secret',result)
        self.assertIn('2gis:12345',self.store.identity_index.known('other'))

    def test_default_factory_wires_public_transport_safe_http_and_closes_after_failure(self):
        import dgis_transport
        calls=[]
        class Transport:
            def __init__(inner,**kw):calls.append(('transport',threading.get_ident(),kw))
            def get(inner,url):raise AssertionError('No network')
            def close(inner):calls.append(('closed',threading.get_ident()))
        class Reader:
            def __init__(inner,**kw):calls.append(('reader',threading.get_ident(),kw))
            def run(inner,*args,**kwargs):raise RuntimeError('TESTONLY worker error')
        manager=server.Manager(self.store,dgis_profile_busy=lambda p:False);self.addCleanup(manager.close)
        with patch.object(dgis_transport,'PublicBrowserTransport',Transport),patch.object(d,'Reader',Reader):
            job=manager.start(dict(kind='dgis',settings=SETTINGS));manager.join()
        self.assertEqual([c[0] for c in calls],['transport','reader','closed'])
        self.assertEqual(len({c[1] for c in calls}),1);self.assertNotEqual(calls[0][1],threading.get_ident())
        self.assertEqual(calls[0][2]['profile_dir'],self.store.path/'2gis-public-profile')
        self.assertIsInstance(calls[1][2]['website_fetch'].__self__,server.m.SafeHTTP)
        self.assertEqual(self.store.get(job['id'])['status'],'failed')

class DgisHTTP(unittest.TestCase):
    setUp=http_fixture.HTTPTests.setUp
    stop=http_fixture.HTTPTests.stop
    request=http_fixture.HTTPTests.request

    def test_google_source_client_dto_is_allowlisted(self):
        for client in ('visible','headless'):
            self.assertEqual(server.google_maps_auth_response({'phase':'connected','connected':True,'source_client':client})['source_client'],client)
        self.assertNotIn('source_client',server.google_maps_auth_response({'source_client':'private-details'}))

    def test_google_source_check_visible_is_explicit_boolean_only(self):
        job=self.store.create(dict(kind='google_maps',settings=SETTINGS))
        for visible in (None,False,True):
            body={'job_id':job['id']}
            if visible is not None:body['visible']=visible
            with patch.object(self.manager.google_maps_auth,'check_source',return_value={'phase':'connected','connected':True}) as check:
                code,_,_=self.request('/api/google-maps/auth/check-source','POST',body)
                self.assertEqual(code,200)
                self.assertEqual(check.call_args.kwargs,{'visible':True} if visible is True else {})
        with patch.object(self.manager.google_maps_auth,'check_source') as check:
            for extra in ({'visible':1},{'visible':'true'},{'visible':True,'other':True}):
                code,_,_=self.request('/api/google-maps/auth/check-source','POST',{'job_id':job['id']}|extra)
                self.assertEqual(code,400)
            check.assert_not_called()
    def test_post_readback_selected_export_and_validation_errors(self):
        class Reader:
            def run(inner,*args,**kwargs):return dict(status='completed',results=[ROW],progress={},summary={'reason':'limit_reached'},errors=[])
        self.manager.dgis_reader_factory=lambda p:Reader();self.manager.dgis_profile_busy=lambda p:False
        code,error,_=self.request('/api/jobs','POST',dict(kind='dgis',settings=SETTINGS|{'city':'Казань'}))
        self.assertEqual(code,400);self.assertIn('2ГИС',error['error']);self.assertEqual(self.store.jobs(),[])
        code,job,_=self.request('/api/jobs','POST',dict(kind='dgis',settings=SETTINGS));self.assertEqual(code,201,job);self.manager.join()
        code,saved,_=self.request('/api/jobs/'+job['id']);self.assertEqual(saved['kind'],'dgis');self.assertEqual(saved['results'][0]['reviews'],629)
        code,data,_=self.request('/api/exports/selected','POST',{'format':'json','selection':[{'job_id':job['id'],'key':ROW['key']}]})
        self.assertEqual(code,200,data);self.assertEqual(data['results'][0]['ratings_count'],841);self.assertEqual(self.store.leads(),[])

if __name__=='__main__':unittest.main()
