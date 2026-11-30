"""TESTONLY offline launch failure and bounded SSR CPU regressions."""
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import server
import maps_reader as m
from test_maps_reader import row

class DirtyHistoryReopen(unittest.TestCase):
    def test_inventory_only_out_of_band_update_reopens_with_verified_dedup(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-dirty-reopen-') as tmp:
            store=server.Store(tmp)
            old=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
            old=store.update(old['id'],{'status':'completed','results':[{'key':'org:101','name':'TESTONLY old','chain_id':'777','problem_points':[]}]})
            expected=server.Manager(store).search_known('none')
            old['results'][0]['problem_points']=[{'rating':2.9,'address':'TESTONLY'}]
            with store.db:store.db.execute('UPDATE jobs SET data=? WHERE id=?',(json.dumps(old),old['id']))
            with self.assertRaises(m.p.Unavailable):server.Manager(store).search_known('none')
            store.close()
            store=server.Store(tmp)
            try:
                self.assertEqual(server.Manager(store).search_known('none'),expected)
                self.assertEqual(store.get(old['id']),old)
                self.assertEqual(server.Manager(store).search_known(old['id']),set())
            finally:store.close()

    def test_changed_identity_or_malformed_history_still_fail_closed_after_reopen(self):
        for results in ([{'key':'org:999'}],[{'key':[]}],{'bad':True}):
            with self.subTest(results=results),tempfile.TemporaryDirectory(prefix='TESTONLY-dirty-bad-') as tmp:
                store=server.Store(tmp)
                job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
                job=store.update(job['id'],{'status':'completed','results':[{'key':'org:101'}]})
                job['results']=results
                with store.db:store.db.execute('UPDATE jobs SET data=? WHERE id=?',(json.dumps(job),job['id']))
                store.close();store=server.Store(tmp)
                try:
                    with self.assertRaises(m.p.Unavailable):server.Manager(store).search_known('none')
                finally:store.close()

class PrefetchFailureResume(unittest.TestCase):
    def test_source_failures_and_postfetch_failures_are_not_reopened(self):
        for fetched,reason,error in ((1,'source_unavailable','История локальных поисков недоступна; дедуп не подтверждён'),(0,'source_unavailable','source network unavailable'),(0,'blocked','История локальных поисков недоступна; дедуп не подтверждён')):
            with self.subTest(fetched=fetched,reason=reason),tempfile.TemporaryDirectory(prefix='TESTONLY-denied-resume-') as tmp:
                store=server.Store(tmp)
                job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','ranges_mode':True,'until_target':True,'finish_target':True}})
                before=store.update(job['id'],{'status':'failed','summary':{'reason':reason},'progress':{'fetched':fetched},'errors':[{'error':error}]})
                try:
                    with self.assertRaises(server.Conflict):server.Manager(store).resume(job['id'])
                    self.assertEqual(store.get(job['id']),before)
                finally:store.close()

    def test_exact_local_dedup_failure_resumes_same_saved_job_after_verified_reopen(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-local-resume-') as tmp:
            store=server.Store(tmp)
            old=store.create({'kind':'maps','settings':{'query':'TESTONLY old','city':'Москва'}})
            store.update(old['id'],{'status':'completed','results':[{'key':'org:101'}]})
            with store.db:store.db.execute('UPDATE jobs SET data=data WHERE id=?',(old['id'],))
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY new','city':'Москва','ranges_mode':True,'until_target':True,'finish_target':True}})
            manager=server.Manager(store)
            manager.reader_factory=lambda path:m.Reader(sheets=lambda:set(),local_known=lambda:manager.search_known(job['id']),fetch=lambda url:self.fail('network before dedup'))
            manager._run(job,threading.Event())
            failed=store.get(job['id'])
            self.assertEqual(failed['status'],'failed');self.assertEqual(failed['progress']['fetched'],0)
            self.assertEqual(failed['summary']['reason'],'source_unavailable')
            self.assertIsNotNone(store.get_checkpoint(job['id']))
            with self.assertRaises(m.p.Unavailable):manager.resume(job['id'])
            self.assertEqual(store.get(job['id']),failed)
            store.close();store=server.Store(tmp);manager=server.Manager(store)
            try:
                cp=store.get_checkpoint(job['id'])
                store.update(job['id'],{'checkpoint':cp|{'checksum':'TESTONLY corrupt'}})
                with self.assertRaises(ValueError):manager.resume(job['id'])
                self.assertEqual(store.get(job['id']),failed)
                store.update(job['id'],{'checkpoint':None})
                with self.assertRaises(server.Conflict):manager.resume(job['id'])
                self.assertEqual(store.get(job['id']),failed)
                store.update(job['id'],{'checkpoint':cp})
                with patch('server.threading.Thread') as worker:
                    resumed=manager.resume(job['id'])
                    self.assertEqual(resumed['id'],job['id']);self.assertEqual(resumed['status'],'running')
                    self.assertEqual(resumed['settings'],failed['settings'])
                    self.assertEqual(len(store.jobs()),2)
                    worker.return_value.start.assert_called_once()
            finally:store.close()

class SSRDecodeBudget(unittest.TestCase):
    def test_promoted_geography_decodes_original_source_only_once(self):
        source=json.dumps([row(coordinates=[37.61,55.75],compositeAddress={'street':'Тестовая'},isAdvertisement=True)],ensure_ascii=False)
        real=m.p.objects
        calls=[]
        def counted(text):
            if text==source:calls.append(text)
            return real(text)
        with patch.object(m.p,'objects',side_effect=counted):
            result=m.parse_businesses(source,include_promoted=True,include_geography=True)
        self.assertEqual(result[0]['coordinates'],[37.61,55.75])
        self.assertTrue(result[0]['promoted'])
        self.assertEqual(len(calls),1,'original SSR should not be decoded twice for geography')

if __name__=='__main__':unittest.main()
