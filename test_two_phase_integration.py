"""TESTONLY: post-collection registration and safe JSON projection, no live traffic."""
import copy
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import server
import exports

class Integration(unittest.TestCase):
    def test_manager_saves_public_contacts_without_automatic_registration(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-two-phase-') as tmp:
            store=server.Store(Path(tmp)); calls=[]
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','budget_seconds':60,'ranges_mode':True,'until_target':True}})
            result={'status':'completed','results':[{'key':'org:123','name':'TESTONLY','phones':['+79990000000'],'preparation_status':'ready'}], 'progress':{'stage':'finished','elapsed_seconds':2,'shortlisted':1,'prepared':1},'summary':{'reason':'target_reached','collection':{'enabled':True,'shortlisted':1,'prepared':1}},'errors':[]}
            class Reader:
                def run(self,settings,emit,cancel):
                    calls.append('reader');return copy.deepcopy(result)
            def enrich(store_arg,jid,result_arg,cancel,deadline,**kwargs):
                calls.append('forbidden_registration')
                raise AssertionError('User removed account probing from collection')
            manager=server.Manager(store,reader_factory=lambda path:Reader())
            try:
                fake=types.SimpleNamespace(enrich_registration=enrich)
                with patch.dict(sys.modules,{'lead_registration':fake}):manager._run(job,threading.Event())
                saved=store.get(job['id'])
                self.assertEqual(calls,['reader'])
                self.assertEqual(saved['results'],result['results'])
                self.assertNotIn('registration_checks',saved['results'][0])
                self.assertIsNotNone(saved['finished_at'])
                self.assertEqual(saved['summary']['dedup']['mode'],'local')
            finally:manager.close();store.close()

    def test_cancel_after_public_contact_preparation_preserves_rows(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-cancel-preparation-') as tmp:
            store=server.Store(Path(tmp)); event=threading.Event()
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','ranges_mode':True,'until_target':True}})
            result={'status':'completed','results':[{'key':'org:123','phones':[]}], 'progress':{},'summary':{'collection':{'enabled':True}},'errors':[]}
            class Reader:
                def run(self,*args):
                    event.set();return copy.deepcopy(result)
            def enrich(*args,**kwargs):
                raise AssertionError('Account probing must not start')
            manager=server.Manager(store,reader_factory=lambda path:Reader())
            try:
                with patch.dict(sys.modules,{'lead_registration':types.SimpleNamespace(enrich_registration=enrich)}):manager._run(job,event)
                saved=store.get(job['id'])
                self.assertEqual(saved['status'],'cancelled')
                self.assertEqual(saved['summary']['reason'],'cancelled')
                self.assertEqual(saved['progress']['stage'],'finished')
                self.assertEqual(saved['results'],result['results'])
            finally:manager.close();store.close()

    def test_unprepared_rows_do_not_start_phone_lookup_after_source_stop(self):
        from lead_registration import enrich_registration
        with tempfile.TemporaryDirectory(prefix='TESTONLY-pending-registration-') as tmp:
            store=server.Store(Path(tmp))
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
            row={'key':'org:123','phones':['+12025550101'],'preparation_status':'pending'}
            result={'status':'partial','results':[row],'progress':{},'summary':{'reason':'source_unavailable'}}
            try:
                with patch.object(store.registration,'check',side_effect=AssertionError('must not probe stopped/unprepared row')) as check:
                    enriched=enrich_registration(store,job['id'],result,threading.Event(),time.monotonic()+60)
                check.assert_not_called()
                self.assertEqual(enriched['results'][0]['registration_checks'][0]['status'],'pending')
                self.assertIsNone(enriched['results'][0]['registration_checks'][0]['checked_at'])
            finally:store.close()

    def test_json_keeps_preparation_checks_not_private_raw_responses(self):
        check={'provider':'telegram','phone':'+79990000000','status':'confirmed','reason':'resolved_phone','exists':True,'company_identity_verified':False,'checked_at':'2026-10-23T00:00:00Z','url':'https://t.me/example','outbound_allowed':False,'messages_sent':0,'contacts_imported':0,'cached':False,'retry_after':None,'raw_response':{'auth_key':'TESTONLY-SECRET'}}
        job={'id':'a'*32,'results':[{'key':'org:123','name':'TESTONLY','preparation_status':'partial','registration_checks':[check],'secret':'TESTONLY-SECRET'}],'summary':{'collection':{'enabled':True,'shortlisted':1,'prepared':0,'pending':1,'partial':1,'reason':'deadline','secret':'TESTONLY-SECRET'}},'progress':{'shortlisted':1,'prepared':0,'registration_rows':1,'registration_lookups':1}}
        payload,_,_=exports.export_job(job,'json');data=json.loads(payload)
        row=data['results'][0]
        self.assertEqual(row.get('preparation_status'),'partial')
        self.assertEqual(row.get('registration_checks',[{}])[0].get('status'),'confirmed')
        self.assertFalse(row['registration_checks'][0]['company_identity_verified'])
        self.assertNotIn('raw_response',row['registration_checks'][0])
        self.assertNotIn('TESTONLY-SECRET',payload.decode())
        self.assertEqual(data['summary']['collection']['shortlisted'],1)
        self.assertEqual(data['progress']['prepared'],0)
        self.assertEqual(data['progress']['registration_rows'],1)
        self.assertEqual(data['progress']['registration_lookups'],1)
        self.assertEqual(data['summary']['collection']['partial'],1)

if __name__=='__main__':unittest.main()
