"""Temporary-store HTTP regressions: no live service, parser or network fetch."""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from unittest.mock import patch
import server
from contact_refresh import ContactRefresh

KINDS=('maps','google_maps','dgis')

class RefreshSourceIsolation(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.store=server.Store(self.tmp.name)
        self.manager=server.Manager(self.store,dgis_profile_busy=lambda p:False)
        self.refresh=self.manager.contact_refresh
        with closing(sqlite3.connect(self.refresh.path)) as db, db:
            db.execute('CREATE TABLE operations(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
        self.http=server.make_server(self.manager,0)
        self.thread=threading.Thread(target=self.http.serve_forever);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.http.server_port)
    def tearDown(self):
        self.http.shutdown();self.thread.join();self.http.server_close()
        self.manager.close();self.store.close();self.tmp.cleanup()
    def get(self,path):
        try:
            with urllib.request.urlopen(self.base+path) as response:return response.status,json.load(response)
        except urllib.error.HTTPError as error:
            with error:return error.code,json.load(error)
    def save(self,kind,ident,status='completed'):
        op=dict(id=ident,kind=kind,status=status,total=2,processed=1,percent=50,card_details={'same-key':{'private':'detail'}})
        self.refresh._save(op)
        return op
    def test_get_recovers_latest_exact_kind_not_global_operation(self):
        self.save('maps','maps-old');self.save('google_maps','google');self.save('maps','maps-new');self.save('dgis','dgis')
        for kind,ident in [('maps','maps-new'),('google_maps','google'),('dgis','dgis')]:
            with self.subTest(kind=kind):
                code,op=self.get('/api/contact-refresh?kind='+kind)
                self.assertEqual(code,200);self.assertEqual(op['kind'],kind);self.assertEqual(op['id'],ident)
                self.assertNotIn('card_details',op)
        self.assertEqual(self.get('/api/contact-refresh')[1]['id'],'dgis')
    def test_scoped_idle_never_borrows_other_provider(self):
        self.save('google_maps','google','running')
        code,op=self.get('/api/contact-refresh?kind=maps')
        self.assertEqual(code,200);self.assertEqual(op['status'],'idle');self.assertNotIn('id',op)
    def test_invalid_scope_rejected_before_latest_read(self):
        with patch.object(self.refresh,'latest',side_effect=AssertionError('invalid scope read')) as latest:
            for query in ('kind=google','kind=2gis','kind=','kind=maps&kind=dgis','kind=maps&extra=1','extra=maps','kind=Maps','kind=%20maps','kind=maps%20'):
                with self.subTest(query=query):self.assertEqual(self.get('/api/contact-refresh?'+query)[0],400)
            latest.assert_not_called()
    def test_latest_validates_before_io_and_busy_without_kind_checks_all_sources(self):
        self.save('google_maps','google','running')
        self.assertTrue(self.refresh.busy());self.assertTrue(self.refresh.busy('google_maps'));self.assertFalse(self.refresh.busy('maps'))
        for kind in ('google','2gis','',[],{}):
            with self.subTest(kind=kind), patch('contact_refresh.sqlite3.connect',side_effect=AssertionError('invalid scope IO')):
                with self.assertRaises(ValueError):self.refresh.latest(kind)
    def test_recovery_is_per_source_and_only_marks_pending_interrupted(self):
        self.save('maps','maps','running');self.save('google_maps','google');self.save('dgis','dgis','queued')
        recovered=ContactRefresh(self.manager,fetch=lambda u:self.fail('recovery fetch'))
        for kind,status in [('maps','interrupted'),('google_maps','completed'),('dgis','interrupted')]:
            self.assertEqual(recovered.latest(kind)['status'],status)
        self.assertEqual(recovered.latest()['id'],'dgis')

    def test_same_key_refresh_preserves_original_jobs_and_same_kind_admission(self):
        entered=threading.Event();release=threading.Event();calls=[];originals={}
        for kind in KINDS:
            job=self.store.create(dict(kind=kind,settings={'city':'Москва'}))
            row=dict(key='same-key',source={'maps':'yandex','google_maps':'google','dgis':'2gis'}[kind],name=kind,site='https://'+kind.replace('_','-')+'.example/',emails=[],phones=[],telegram=[],vk=[],whatsapp=[])
            self.store.update(job['id'],dict(status='completed',results=[row],checkpoint={'keep':kind}))
            originals[job['id']]=(self.store.get(job['id']),self.store.get_checkpoint(job['id']))
        def fetch(url):
            calls.append(url);entered.set();release.wait(3)
            return '<a href="mailto:fresh@example.org">Email</a>'
        self.refresh.fetch=fetch
        try:
            self.refresh.start(dict(kind='maps',keys=['same-key']))
            self.assertTrue(entered.wait(2))
            with self.assertRaises(server.Conflict):self.refresh.start(dict(kind='maps',keys=['same-key']))
            self.assertEqual(self.get('/api/contact-refresh?kind=google_maps')[1]['status'],'idle')
        finally:
            release.set()
            if self.refresh.thread:self.refresh.thread.join(5)
        self.assertEqual(calls,['https://maps.example/'])
        code,jobs=self.get('/api/jobs');self.assertEqual(code,200)
        for job in jobs:
            self.assertEqual('fresh@example.org' in job['results'][0]['emails'],job['kind']=='maps')
        for ident,(original,checkpoint) in originals.items():
            self.assertEqual(self.store.get(ident),original);self.assertEqual(self.store.get_checkpoint(ident),checkpoint)
        for kind in ('google_maps','dgis'):
            self.refresh.start(dict(kind=kind,keys=['same-key']));self.refresh.thread.join(5)
        self.assertEqual([self.refresh.latest(kind)['kind'] for kind in KINDS],list(KINDS))

    def dgis_job(self):
        job=self.store.create(dict(kind='dgis',settings={'city':'Москва'}))
        self.store.update(job['id'],dict(status='partial',summary={'reason':'source_blocked'},results=[dict(key='2gis:123',source='2gis',firm_id='123',name='Fixture',city='Москва',address='Москва, Тестовая, 1',maps_url='https://2gis.ru/moscow/firm/123',site='https://company.example/',emails=[],phones=[],telegram=[],vk=[],whatsapp=[])]))
        return job
    def test_dgis_profile_conflict_precedes_snapshot_and_operation_write(self):
        self.dgis_job();self.refresh.path.unlink();self.refresh.fetch=lambda url:'<html>offline fixture</html>'
        for manual in (False,True):
            with self.subTest(manual=manual):
                from types import SimpleNamespace
                self.manager.dgis_manual=SimpleNamespace(status=lambda:dict(busy=manual)) if manual else None
                self.manager.dgis_profile_busy=lambda path:not manual
                with self.assertRaises(server.Conflict):self.refresh.start(dict(kind='dgis',keys=['2gis:123']))
                self.assertFalse(self.refresh.path.exists());self.assertFalse((self.store.path/'snapshots').exists());self.assertIsNone(self.refresh.thread)
        self.manager.dgis_manual=None
    def test_dgis_detail_transport_closes_before_releasing_profile_and_contact_fetch_stays_http(self):
        job=self.dgis_job();closing_started=threading.Event();release=threading.Event();calls=[]
        class Transport:
            def __init__(transport,**kwargs):calls.append(('open',threading.get_ident()))
            def get(transport,url):calls.append(('detail',url));return '<html>unavailable detail fixture</html>'
            def close(transport):calls.append(('close',threading.get_ident()));closing_started.set();release.wait(3)
        def http(url):calls.append(('http',url));return '<html>contact fixture</html>'
        try:
            with patch('dgis_transport.PublicBrowserTransport',Transport),patch('maps_reader.SafeHTTP') as safe:
                safe.return_value.get=http
                self.refresh.start(dict(kind='dgis',keys=['2gis:123']))
                self.assertTrue(closing_started.wait(2),'detail browser not owned/closed')
                self.assertTrue(self.refresh.busy('dgis'))
                with self.assertRaises(server.Conflict):self.manager.dgis_manual_start(job['id'])
                with self.assertRaises(server.Conflict):self.manager._require_slot('dgis')
                release.set();self.refresh.thread.join(5)
        finally:release.set();self.refresh.thread.join(5)
        self.assertEqual([c[0] for c in calls],['open','detail','http','close'])
        self.assertEqual(calls[0][1],calls[-1][1]);self.assertNotEqual(calls[0][1],threading.get_ident())
        self.assertFalse(self.refresh.busy('dgis'));self.assertEqual(self.refresh.latest('dgis')['status'],'completed')
    def test_google_auth_callback_refuses_same_kind_refresh(self):
        self.save('google_maps','google','running')
        self.assertTrue(self.manager.google_maps_auth._search_busy())

    def test_terminal_save_does_not_release_kind_before_worker_returns(self):
        terminal=threading.Event();release=threading.Event()
        job=self.store.create(dict(kind='maps',settings={'city':'Москва'}))
        self.store.update(job['id'],dict(status='completed',results=[dict(key='held',name='Held')]))
        def worker(op,rows):
            op['status']='completed';self.refresh._save(op);terminal.set();release.wait(5)
        try:
            with patch.object(self.refresh,'_run',worker):
                self.refresh.start(dict(kind='maps',keys=['held']))
                self.assertTrue(terminal.wait(2));self.assertEqual(self.refresh.latest('maps')['status'],'completed')
                self.assertTrue(self.refresh.busy('maps'));self.assertTrue(self.refresh.busy());self.assertFalse(self.refresh.busy('google_maps'))
                with self.assertRaises(server.Conflict):self.refresh.start(dict(kind='maps',keys=['held']))
                with self.assertRaises(server.Conflict):self.manager._require_slot('maps')
        finally:
            release.set()
            if self.refresh.thread:self.refresh.thread.join(6)
        self.assertFalse(self.refresh.busy('maps'))

    def test_two_provider_workers_run_independently_and_shutdown_waits_for_both(self):
        entered={kind:threading.Event() for kind in ('maps','google_maps')}
        release={kind:threading.Event() for kind in entered};originals={};workers=[];closed=threading.Event();errors=[]
        for kind in entered:
            job=self.store.create(dict(kind=kind,settings={'city':'Москва'}))
            self.store.update(job['id'],dict(status='completed',results=[dict(key='shared',name=kind,site='https://'+kind.replace('_','-')+'.example/')],checkpoint={'original':kind}))
            originals[job['id']]=(self.store.get(job['id']),self.store.get_checkpoint(job['id']))
        def fetch(url):
            kind='google_maps' if 'google-maps' in url else 'maps'
            entered[kind].set();release[kind].wait(5)
            return '<a href="mailto:'+kind+'@example.org">Email</a>'
        def close():
            try:self.manager.close()
            except Exception as error:errors.append(error)
            finally:closed.set()
        self.refresh.fetch=fetch
        try:
            first=self.refresh.start(dict(kind='maps',keys=['shared']));workers.append(self.refresh.thread)
            self.assertTrue(entered['maps'].wait(2))
            second=self.refresh.start(dict(kind='google_maps',keys=['shared']));workers.append(self.refresh.thread)
            self.assertTrue(entered['google_maps'].wait(2))
            for kind,ident in [('maps',first['id']),('google_maps',second['id'])]:
                self.assertTrue(self.refresh.busy(kind));self.assertEqual(self.get('/api/contact-refresh?kind='+kind)[1]['id'],ident)
                with self.assertRaises(server.Conflict):self.refresh.start(dict(kind=kind,keys=['shared']))
                request=urllib.request.Request(self.base+'/api/contact-refresh',data=json.dumps(dict(kind=kind,keys=['shared'])).encode(),headers={'Origin':self.base,'X-Repustar-Request':'1','Content-Type':'application/json'})
                with self.assertRaises(urllib.error.HTTPError) as conflict:urllib.request.urlopen(request)
                try:self.assertEqual(conflict.exception.code,409)
                finally:conflict.exception.close()
            self.assertTrue(self.refresh.busy());self.assertFalse(self.refresh.busy('dgis'))
            closer=threading.Thread(target=close);closer.start()
            # The newest worker finishes first; shutdown must still wait for the older one.
            release['google_maps'].set();workers[1].join(2)
            self.assertFalse(workers[1].is_alive());self.assertFalse(closed.wait(.1))
            self.assertTrue(self.manager.lock.acquire(timeout=.5),'shutdown holds admission lock while joining')
            self.manager.lock.release();release['maps'].set();closer.join(3)
            self.assertTrue(closed.is_set());self.assertEqual(errors,[])
            self.assertTrue(all(not worker.is_alive() for worker in workers));self.assertFalse(self.refresh.busy())
            for kind in entered:self.assertEqual(self.refresh.latest(kind)['status'],'completed')
            for ident,(original,checkpoint) in originals.items():
                self.assertEqual(self.store.get(ident),original);self.assertEqual(self.store.get_checkpoint(ident),checkpoint)
        finally:
            for event in release.values():event.set()
            for worker in workers:worker.join(6)
            if 'closer' in locals():closer.join(6)

if __name__=='__main__':unittest.main()
