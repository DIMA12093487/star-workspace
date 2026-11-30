"""Google source integration; isolated workspaces, no production requests."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import server
import maps_reader as m
import exports

ROW = dict(key='google:12345', source='google', google_place_id='12345', name='TESTONLY Google',
           city='Москва', address='Москва, Тестовая, 1', maps_url='https://www.google.com/maps?cid=12345',
           phones=['+74950000000'], emails=[], telegram=[], whatsapp=[], vk=[], site='', rating=4.2, reviews=23)

class GoogleSourceIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=server.Store(self.tmp.name)
        self.addCleanup(self.store.close)

    def create(self):
        return self.store.create({'kind':'google_maps','settings':{'query':'мебель','city':'Москва','limit':1,
                                  'ranges_mode':True,'until_target':True,'finish_target':True}})

    def test_store_accepts_google_preserves_kind_and_indexes_namespace(self):
        job=self.create()
        self.assertEqual(job['kind'],'google_maps')
        self.store.update(job['id'],{'status':'completed','results':[ROW]})
        keys=self.store.identity_index.known('other')
        self.assertIn('google:12345',keys)
        self.assertNotIn('org:12345',keys)
        self.assertEqual(self.store.get(job['id'])['results'][0]['source'],'google')
        self.assertEqual(self.store.import_leads({'job_id':job['id'],'keys':['google:12345']})['imported'],1)

    def test_google_reader_dispatch_is_separate_from_yandex_factory(self):
        calls=[]
        class Reader:
            def run(self,settings,callback,event,resume=None):
                calls.append('google')
                return dict(status='completed',results=[ROW],progress={'accepted':1},
                            summary={'reason':'target_reached','accepted':1,'requested':1,'shortfall':0},errors=[])
        manager=server.Manager(self.store,reader_factory=lambda path:self.fail('Google dispatched to Yandex'),
                               google_reader_factory=lambda path:Reader())
        self.addCleanup(manager.close)
        manager.google_maps_auth._set('connected','TESTONLY verified offline UI')
        job=manager.start({'kind':'google_maps','settings':{'query':'мебель','city':'Москва','limit':1}})
        manager.join()
        self.assertEqual(calls,['google'])
        self.assertEqual(self.store.get(job['id'])['status'],'completed')

    def test_google_resume_preserves_same_job_and_private_queue(self):
        job=self.create()
        checkpoint={'source':'google','settings':job['settings'],'results':[], 'queue':['TESTONLY queue']}
        self.store.update(job['id'],{'status':'cancelled','checkpoint':checkpoint,'summary':job['summary']|{'reason':'cancelled'}})
        calls=[]
        class Reader:
            def run(self,settings,callback,event,resume=None):
                calls.append(resume)
                return dict(status='completed',results=[ROW],progress={'accepted':1},
                            summary={'reason':'target_reached','accepted':1,'requested':1,'shortfall':0},errors=[])
        manager=server.Manager(self.store,reader_factory=lambda path:self.fail('Yandex resume used'),
                               google_reader_factory=lambda path:Reader())
        self.addCleanup(manager.close)
        manager.google_maps_auth._set('connected','TESTONLY verified offline UI')
        resumed=manager.resume(job['id']);manager.join()
        self.assertEqual(resumed['id'],job['id'])
        self.assertEqual(len(self.store.jobs()),1)
        self.assertEqual(calls,[checkpoint])
        self.assertNotIn('checkpoint',self.store.get(job['id']))
        self.assertEqual(self.store.get(job['id'])['status'],'completed')

    def test_google_resume_refuses_missing_wrong_source_or_wrong_settings_queue(self):
        job=self.create()
        manager=server.Manager(self.store)
        self.addCleanup(manager.close)
        for checkpoint in [None,{'source':'yandex','settings':job['settings']},
                           {'source':'google','settings':job['settings']|{'city':'Казань'}}]:
            self.store.update(job['id'],{'status':'cancelled','checkpoint':checkpoint,'summary':job['summary']|{'reason':'cancelled'}})
            with self.assertRaises(server.Conflict):manager.resume(job['id'])
            self.assertEqual(self.store.get(job['id'])['status'],'cancelled')

    def test_export_keeps_google_provenance_and_neutral_link_header(self):
        job=self.create()
        saved=self.store.update(job['id'],{'status':'completed','results':[ROW]})
        data,_,_=exports.export_job(saved,'json')
        projected=json.loads(data)
        self.assertEqual(projected['kind'],'google_maps')
        self.assertEqual(projected['results'][0]['source'],'google')
        self.assertEqual(projected['results'][0]['google_place_id'],'12345')
        self.assertIn('Ссылка на карты',exports.HEADERS)
        self.assertEqual(exports._table_row(projected['results'][0])[9],ROW['maps_url'])

from test_server import HTTPTests

class GoogleSourceHTTPTests(unittest.TestCase):
    setUp=HTTPTests.setUp
    stop=HTTPTests.stop
    request=HTTPTests.request

    def test_google_post_readback_and_selected_json_export(self):
        class Reader:
            def run(self,settings,callback,event,resume=None):
                return dict(status='completed',results=[ROW],progress={'accepted':1},
                            summary={'reason':'target_reached','accepted':1,'requested':1,'shortfall':0},errors=[])
        self.manager.google_reader_factory=lambda path:Reader()
        self.manager.google_maps_auth._set('connected','TESTONLY verified offline UI')
        status,job,_=self.request('/api/jobs','POST',{'kind':'google_maps','settings':{'query':'мебель','city':'Москва','limit':1}})
        self.assertEqual(status,201,job)
        self.manager.join()
        status,saved,_=self.request('/api/jobs/'+job['id'])
        self.assertEqual(status,200)
        self.assertEqual(saved['kind'],'google_maps')
        self.assertEqual(saved['status'],'completed')
        self.assertEqual(saved['results'][0]['maps_url'],ROW['maps_url'])
        status,exported,_=self.request('/api/exports/selected','POST',
                           {'format':'json','selection':[{'job_id':job['id'],'key':ROW['key']}]})
        self.assertEqual(status,200,exported)
        self.assertEqual(exported['results'][0]['source'],'google')
        self.assertEqual(exported['results'][0]['google_place_id'],'12345')
        self.assertEqual(len(self.store.jobs()),1)
        self.assertEqual(self.store.leads(),[])

if __name__=='__main__':unittest.main()
