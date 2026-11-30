import json
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
import os
from contextlib import closing
from pathlib import Path
import server

class SelectedRefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.store=server.Store(self.tmp.name)
        self.manager=server.Manager(self.store,dgis_profile_busy=lambda p:False)
        self.row=dict(key='org:1',name='Keep Name',site='https://company.example/',site_candidates=[],phones=['+79990000000'],emails=['old@example.org'],telegram=[],vk=[],whatsapp=[],preparation_status='ready',contact_preparation=dict(version=1,complete=True,remaining=0,social_cache={},sources={},visited=['https://company.example/'],queue=[]))
        self.job=self.store.create(dict(kind='maps',settings={'city':'Москва'}))
        self.store.update(self.job['id'],dict(status='completed',results=[self.row,dict(self.row,key='org:2',site='https://unselected.example/')],checkpoint={'secret':'unchanged'}))
        self.original=self.store.get(self.job['id']);self.checkpoint=self.store.get_checkpoint(self.job['id'])
        self.http=server.make_server(self.manager,0)
        self.thread=threading.Thread(target=self.http.serve_forever);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.http.server_port)
    def tearDown(self):
        self.http.shutdown();self.thread.join();self.http.server_close();self.manager.close();self.store.close();self.tmp.cleanup()
    def request(self,path,body=None):
        req=urllib.request.Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers={'Origin':self.base,'X-Repustar-Request':'1','Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req) as r:return r.status,json.load(r)
        except urllib.error.HTTPError as e:
            with e:return e.code,json.load(e)
    def wait(self):
        for _ in range(300):
            code,op=self.request('/api/contact-refresh')
            if op.get('status') not in ('running','queued'):return op
            time.sleep(.01)
        self.fail('refresh did not finish')
    def test_selected_fresh_additive_http(self):
        calls=[]
        def fetch(url):
            calls.append(url);return '<html><body><a href="mailto:new@example.org">Email</a></body></html>'
        self.manager.contact_refresh.fetch=fetch
        self.assertEqual(self.request('/api/contact-refresh')[1]['status'],'idle')
        status,op=self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))
        self.assertEqual(status,202)
        done=self.wait();self.assertEqual(done['status'],'completed');self.assertEqual(done['processed'],1);self.assertEqual(done['percent'],100)
        rows=self.request('/api/jobs')[1][0]['results']
        self.assertEqual(calls,['https://company.example/'])
        self.assertIn('new@example.org',rows[0]['emails']);self.assertIn('old@example.org',rows[0]['emails']);self.assertNotIn('new@example.org',rows[1]['emails'])
        self.assertEqual(rows[0]['name'],'Keep Name')
        self.assertEqual(self.store.get(self.job['id']),self.original);self.assertEqual(self.store.get_checkpoint(self.job['id']),self.checkpoint)
        self.assertTrue(list(Path(self.tmp.name).glob('snapshots/contact-refresh-*/*.sqlite3')))

    def test_validation_conflicts_and_source_slots(self):
        calls=[];entered=threading.Event();release=threading.Event()
        def fetch(url):
            calls.append(url);entered.set();release.wait(3);return '<html>ok</html>'
        self.manager.contact_refresh.fetch=fetch
        for body in ({'kind':'maps','keys':[]},{'kind':'maps','keys':['org:1','org:1']},{'kind':'google_maps','keys':['org:1']},{'kind':'maps','keys':['org:1','missing']},{'kind':'maps','keys':[{}]}):
            self.assertEqual(self.request('/api/contact-refresh',body)[0],400)
        self.assertFalse(calls)
        self.assertFalse((Path(self.tmp.name)/'contact-refresh.sqlite3').exists())
        try:
            self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],202)
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],409)
            with self.assertRaises(server.Conflict):self.manager._require_slot('maps')
            self.manager._require_slot('google_maps')
        finally:release.set();self.wait()

    def test_unexpected_failure_counts_attempt_and_keeps_original(self):
        def fetch(url):raise RuntimeError('fixture programming error')
        self.manager.contact_refresh.fetch=fetch
        with self.assertLogs(level='ERROR'):
            self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],202)
            op=self.wait()
        self.assertEqual(op['status'],'failed');self.assertEqual(op['processed'],1)
        self.assertEqual(self.store.get(self.job['id']),self.original)

    def test_real_preparation_eight_social_types_and_repeat_is_fresh(self):
        calls=[]
        urls=['https://t.me/fixtureperson'+str(i) for i in range(8)]
        def fetch(url):
            calls.append(url)
            if url=='https://company.example/':return '<html><body>'+''.join('<a href="'+u+'">Contact</a>' for u in urls)+'</body></html>'
            return '<div class="tgme_page"><div class="tgme_page_extra">@fixtureperson</div><a class="tgme_action_button_new">Send Message</a></div>'
        self.manager.contact_refresh.fetch=fetch
        for _ in range(2):
            self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],202)
            self.assertEqual(self.wait()['status'],'completed')
            self.manager.contact_refresh.thread.join()
        rows=self.request('/api/jobs')[1][0]['results']
        self.assertEqual({u:rows[0]['social_contact_types'][u] for u in urls},dict.fromkeys(urls,'telegram'))
        self.assertEqual(len(calls),18)
        self.assertEqual(self.store.get(self.job['id']),self.original)

    def test_expected_source_failure_continues_dedup_locks_and_restart(self):
        import sqlite3
        from social_contact_overlay import apply_saved_social_contacts
        from contact_refresh import ContactRefresh
        duplicate=self.store.create(dict(kind='maps',settings={'city':'Москва'}))
        self.store.update(duplicate['id'],dict(status='completed',results=[self.row]))
        calls=[]
        def fetch(url):
            calls.append(url)
            if url=='https://company.example/':raise server.m.p.Unavailable('offline fixture')
            return '<html><a href="mailto:new@example.org">Email</a></html>'
        self.manager.contact_refresh.fetch=fetch
        self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1','org:2']))[0],202)
        op=self.wait();self.manager.contact_refresh.thread.join()
        self.assertEqual(op['status'],'completed');self.assertEqual(op['processed'],2);self.assertEqual(op['unavailable'],1)
        self.assertEqual(len(calls),2)
        locked=dict(self.row,key='org:2',manual_fields=['emails'])
        self.assertEqual(apply_saved_social_contacts(locked,self.tmp.name)['emails'],['old@example.org'])
        path=Path(self.tmp.name)/'contact-refresh.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            op['status']='running';db.execute('UPDATE operations SET data=? WHERE id=?',(json.dumps(op),op['id']))
        recovered=ContactRefresh(self.manager,fetch=lambda u:self.fail('network on recovery'))
        self.assertEqual(recovered.latest()['status'],'interrupted')
        self.assertEqual(self.store.get(self.job['id']),self.original)

    def test_vk_alias_projection_respects_manual_type_lock(self):
        from social_contact_overlay import apply_saved_social_contacts
        url='https://vk.ru/fixturevk';alias='https://vk.com/fixturevk'
        row=dict(self.row,vk=[url],social_contact_types={url:'unknown',alias:'unknown'})
        self.store.update(self.job['id'],dict(results=[row]))
        def fetch(address):
            if address==alias:return '<script type="application/ld+json">{"@type":"Group","url":"'+alias+'"}</script>'
            return '<html>Company</html>'
        self.manager.contact_refresh.fetch=fetch
        self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],202)
        self.assertEqual(self.wait()['status'],'completed')
        projected=self.request('/api/jobs')[1][0]['results'][0]
        self.assertEqual(projected['social_contact_types'],{url:'vk_community',alias:'vk_community'})
        locked=dict(row,social_contact_type_locks={alias:True})
        self.assertEqual(apply_saved_social_contacts(locked,self.tmp.name)['social_contact_types'],row['social_contact_types'])

    def test_company_patch_canonical_affirmative_consistency(self):
        import sqlite3
        from social_contact_overlay import apply_saved_social_contacts
        url='https://vk.ru/example';alias='https://vk.com/example'
        cases=[('vk', {url:'vk_community'}, 'unknown'),
               ('vk_community', {url:'vk'}, 'unknown'),
               ('vk', {url:'vk'}, 'vk'),
               ('vk_community', {url:'vk_community'}, 'vk_community'),
               ('unknown', {url:'vk',alias:'vk_community'}, 'unknown')]
        path=Path(self.tmp.name)/'contact-refresh.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE company_patches(key TEXT PRIMARY KEY,data TEXT NOT NULL)')
        for prior,types,expected in cases:
            with self.subTest(prior=prior,types=types):
                row=dict(self.row,vk=[url],social_contact_types={url:prior,alias:'unknown'})
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute('INSERT OR REPLACE INTO company_patches VALUES(?,?)',(row['key'],json.dumps(dict(social_contact_types=types))))
                projected=apply_saved_social_contacts(row,self.tmp.name)
                self.assertEqual(projected['social_contact_types'][url],prior if prior!='unknown' else expected)
                self.assertEqual(projected['social_contact_types'][alias],expected)
                locked=dict(row,social_contact_type_locks={alias:True})
                self.assertEqual(apply_saved_social_contacts(locked,self.tmp.name)['social_contact_types'],row['social_contact_types'])

    def test_source_search_conflict_does_not_start_work(self):
        self.store.update(self.job['id'],dict(status='running'))
        self.manager.contact_refresh.fetch=lambda u:self.fail('fetch while source searching')
        self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],409)
        self.assertEqual(self.request('/api/contact-refresh')[1]['status'],'idle')
        self.assertFalse((Path(self.tmp.name)/'contact-refresh.sqlite3').exists())

    def test_closed_manager_rejects_before_any_refresh_io(self):
        from unittest.mock import patch
        self.manager.close()
        with patch.object(self.store,'jobs',side_effect=AssertionError('store read after close')):
            with self.assertRaises(server.Conflict):
                self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
        self.assertFalse(self.manager.contact_refresh.path.exists())
        self.assertFalse((Path(self.tmp.name)/'snapshots').exists())
        self.assertIsNone(self.manager.contact_refresh.thread)

    def test_shutdown_wins_admission_lock_race(self):
        entered=threading.Event();errors=[]
        original=self.manager.lock
        class Gate:
            def __enter__(gate):
                if threading.current_thread().name=='refresh-admission':entered.set()
                original.acquire()
            def __exit__(gate,*args):original.release()
        self.manager.lock=Gate()
        def admit():
            try:self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
            except Exception as error:errors.append(error)
        self.manager.contact_refresh.fetch=lambda url:self.fail('fetch after shutdown')
        with original:
            thread=threading.Thread(target=admit,name='refresh-admission');thread.start()
            self.assertTrue(entered.wait(1))
            self.manager.close()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors),1)
        self.assertIsInstance(errors[0],server.Conflict)
        self.assertFalse(self.manager.contact_refresh.path.exists())
        self.assertFalse((Path(self.tmp.name)/'snapshots').exists())

    def test_manager_close_waits_for_bounded_refresh(self):
        entered=threading.Event();release=threading.Event()
        def fetch(url):
            entered.set();release.wait(2);return '<html>done</html>'
        self.manager.contact_refresh.fetch=fetch
        self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],202)
        self.assertTrue(entered.wait(1))
        timer=threading.Timer(.1,release.set);timer.start()
        try:
            self.manager.close()
            self.assertEqual(self.manager.contact_refresh.latest()['status'],'completed')
        finally:release.set();timer.join();self.manager.contact_refresh.thread.join()

if __name__=='__main__':unittest.main()
