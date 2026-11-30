"""Independent source workers. All readers/data synthetic; no live network."""
import tempfile
import threading
import unittest
from unittest.mock import patch
import server

KINDS=('maps','google_maps','dgis')
SETTINGS=dict(query='мебель',city='Москва',limit=2,ranges_mode=True,until_target=True,finish_target=True)

def body(kind):return dict(kind=kind,settings=SETTINGS)

def result(event):
    return dict(status='cancelled' if event.is_set() else 'completed',results=[],progress={},summary={'reason':'cancelled' if event.is_set() else 'coverage_limit'},errors=[])

class SourceConcurrency(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=server.Store(self.tmp.name);self.addCleanup(self.store.close)
        self.entered={k:threading.Event() for k in KINDS}
        self.release={k:threading.Event() for k in KINDS};self.events={}
        outer=self
        class Reader:
            def __init__(self,kind):self.kind=kind
            def run(self,settings,callback,event,resume=None):
                outer.events[self.kind]=event;outer.entered[self.kind].set()
                if not outer.release[self.kind].wait(5):raise RuntimeError('TESTONLY timeout')
                return result(event)
        self.manager=server.Manager(self.store,reader_factory=lambda path:Reader('maps'),google_reader_factory=lambda path:Reader('google_maps'),dgis_reader_factory=lambda path:Reader('dgis'),dgis_profile_busy=lambda path:False)
        self.manager.google_maps_auth._set('connected','TESTONLY synthetic auth')
        self.addCleanup(self.manager.close)
        self.addCleanup(lambda:[event.set() for event in self.release.values()])
    def start(self,kind):
        job=self.manager.start(body(kind));self.assertTrue(self.entered[kind].wait(2));return job
    def test_store_slots_are_per_source_including_queued(self):
        jobs=[self.store.create(body(k)) for k in KINDS]
        for job in jobs:
            self.store.update(job['id'],{'status':'queued'})
            with self.assertRaises(server.Conflict):self.store.create(body(job['kind']))
    def resumable_dgis(self):
        import dgis_reader
        job=self.store.create(body('dgis'));captures=[];stop=threading.Event();stop.set()
        dgis_reader.Reader(fetch=lambda url:self.fail('network forbidden')).run(job['settings'],captures.append,stop)
        checkpoint=captures[-1]['checkpoint']
        self.store.update(job['id'],dict(status='cancelled',checkpoint=checkpoint,summary=job['summary']|{'reason':'cancelled'}))
        return job,checkpoint
    def test_resume_valid_frontier_while_other_source_active(self):
        job,checkpoint=self.resumable_dgis();self.start('maps')
        self.assertEqual(self.manager.resume(job['id'])['id'],job['id'])
        self.assertTrue(self.entered['dgis'].wait(2))
        self.assertEqual(self.store.get_checkpoint(job['id']),checkpoint)
        self.assertFalse(self.events['maps'].is_set())
    def test_start_resume_race_same_source_has_one_winner(self):
        job,_=self.resumable_dgis();barrier=threading.Barrier(3);out=[]
        def contender(operation):
            barrier.wait()
            try:out.append(('ok',operation()))
            except server.Conflict:out.append(('conflict',None))
        threads=[threading.Thread(target=contender,args=(op,)) for op in (lambda:self.manager.start(body('dgis')),lambda:self.manager.resume(job['id']))]
        for t in threads:t.start()
        barrier.wait()
        for t in threads:t.join(3);self.assertFalse(t.is_alive())
        self.assertEqual(sorted(x[0] for x in out),['conflict','ok'])
        self.assertEqual(sum(j['status']=='running' for j in self.store.jobs()),1)
    def test_stale_and_orphan_cancel_do_not_mutate_or_signal(self):
        stale=self.store.create(body('google_maps'));self.store.update(stale['id'],{'status':'completed'})
        active=self.start('maps');orphan=self.store.create(body('dgis'))
        alias=threading.Event();self.manager.cancel_event=alias;self.manager.active_id=orphan['id']
        self.assertEqual(self.manager.cancel(orphan['id'])['status'],'running')
        self.assertEqual(self.manager.cancel(stale['id'])['status'],'completed')
        with self.assertRaises(KeyError):self.manager.cancel('f'*32)
        self.assertFalse(alias.is_set());self.assertFalse(self.events['maps'].is_set())
    def test_terminal_status_keeps_slot_through_cleanup(self):
        closing=threading.Event();finish=threading.Event();self.addCleanup(finish.set)
        class Reader:
            def run(inner,*args,**kwargs):return result(threading.Event())
            def close(inner):closing.set();finish.wait(4)
        self.manager.dgis_reader_factory=lambda path:Reader()
        job=self.manager.start(body('dgis'));self.assertTrue(closing.wait(2))
        self.assertEqual(self.store.get(job['id'])['status'],'completed')
        self.assertTrue(self.manager.search_busy('dgis'))
        with self.assertRaises(server.Conflict):self.manager.start(body('dgis'))
        with self.assertRaises(server.Conflict):self.manager.resume(job['id'])
        self.start('maps');finish.set()
    def test_factory_failure_releases_slot(self):
        def fail(path):raise RuntimeError('TESTONLY factory failure')
        self.manager.dgis_reader_factory=fail
        job=self.manager.start(body('dgis'));self.manager.join()
        self.assertEqual(self.store.get(job['id'])['status'],'failed')
        self.assertFalse(self.manager.search_busy('dgis'))
        self.manager.start(body('dgis'));self.manager.join()
    def test_resume_thread_constructor_failure_rolls_back_and_can_retry(self):
        job,checkpoint=self.resumable_dgis()
        with patch('server.threading.Thread',side_effect=RuntimeError('TESTONLY constructor')):
            with self.assertRaises(RuntimeError):self.manager.resume(job['id'])
        saved=self.store.get(job['id']);self.assertEqual(saved['status'],'interrupted')
        self.assertEqual(self.store.get_checkpoint(job['id']),checkpoint)
        self.assertFalse(self.manager.search_busy('dgis'))
        self.manager.resume(job['id']);self.assertTrue(self.entered['dgis'].wait(2))
    def test_worker_run_and_cleanup_failures_release_slot(self):
        class Reader:
            def run(inner,*args,**kwargs):raise RuntimeError('TESTONLY reader')
            def close(inner):raise RuntimeError('TESTONLY cleanup')
        self.manager.dgis_reader_factory=lambda path:Reader()
        job=self.manager.start(body('dgis'));self.manager.join()
        saved=self.store.get(job['id']);self.assertEqual(saved['status'],'failed')
        self.assertEqual(len(saved['errors']),2);self.assertFalse(self.manager.search_busy('dgis'))
        self.manager.start(body('dgis'));self.manager.join()
    def test_thread_start_failure_rolls_back_slot_preserves_other_worker(self):
        self.start('maps')
        with patch.object(threading.Thread,'start',side_effect=RuntimeError('TESTONLY thread start')):
            with self.assertRaises(RuntimeError):self.manager.start(body('dgis'))
        failed=next(j for j in self.store.jobs() if j['kind']=='dgis')
        self.assertEqual(failed['status'],'interrupted');self.assertIsNotNone(failed['finished_at'])
        self.assertFalse(self.manager.search_busy('dgis'));self.assertTrue(self.manager.search_busy('maps'))
        self.start('dgis')
    def test_close_cancels_all_and_joins_without_holding_lock(self):
        outer=self;done=[]
        class Reader:
            def __init__(inner,kind):inner.kind=kind
            def run(inner,settings,callback,event,resume=None):
                outer.entered[inner.kind].set();outer.assertTrue(event.wait(3))
                with outer.manager.lock:done.append(inner.kind)
                return result(event)
        self.manager.reader_factory=lambda path:Reader('maps')
        self.manager.google_reader_factory=lambda path:Reader('google_maps')
        self.manager.dgis_reader_factory=lambda path:Reader('dgis')
        for kind in KINDS:self.start(kind)
        self.manager.close();self.assertEqual(set(done),set(KINDS));self.assertFalse(self.manager.search_busy())
        with self.assertRaises(server.Conflict):self.manager.start(body('maps'))
    def test_default_dgis_transport_uses_exact_job_event_not_alias(self):
        import dgis_reader,dgis_transport
        captured={};ready=threading.Event();proceed=threading.Event();self.addCleanup(proceed.set)
        original=self.manager._production_dgis_reader
        def factory(path):
            ready.set();self.assertTrue(proceed.wait(3));return original(path)
        class Transport:
            def __init__(inner,**kwargs):captured.update(kwargs)
            def get(inner,url):raise AssertionError('No network')
            def close(inner):pass
        class Reader:
            def __init__(inner,**kwargs):pass
            def run(inner,settings,callback,event,resume=None):
                captured['reader_event']=event;return result(event)
        self.manager.dgis_reader_factory=factory
        with patch.object(dgis_transport,'PublicBrowserTransport',Transport),patch.object(dgis_reader,'Reader',Reader):
            job=self.manager.start(body('dgis'));self.assertTrue(ready.wait(2))
            self.start('maps');alias=self.manager.cancel_event;proceed.set()
            self.release['maps'].set();self.manager.join()
        self.assertIs(captured['cancel'],captured['reader_event']);self.assertIsNot(captured['cancel'],alias)
    def test_auth_and_manual_busy_callbacks_only_own_source(self):
        job=self.store.create(body('dgis'));self.store.update(job['id'],dict(status='blocked',summary={'reason':'source_blocked'}))
        self.start('maps');self.assertFalse(self.manager.google_maps_auth._search_busy())
        captured={}
        class Manual:
            def __init__(inner,path,**kwargs):captured.update(kwargs)
            def start(inner,*args):self.assertFalse(captured['search_busy']())
            def status(inner):return {'phase':'waiting','busy':True}
            def close(inner):pass
        with patch('dgis_manual.ManualChallengeService',Manual):
            self.manager.dgis_manual_start(job['id'])
        self.start('google_maps');self.assertTrue(self.manager.google_maps_auth._search_busy())
        self.assertFalse(captured['search_busy']())
        with self.assertRaises(server.Conflict):self.manager.start(body('dgis'))
    def test_three_real_workers_and_per_id_cancel(self):
        jobs={k:self.start(k) for k in KINDS}
        self.assertEqual(len({id(e) for e in self.events.values()}),3)
        for kind in KINDS:self.assertTrue(self.manager.search_busy(kind))
        self.manager.cancel(jobs['maps']['id']);self.manager.cancel(jobs['maps']['id'])
        self.assertTrue(self.events['maps'].is_set())
        self.assertFalse(self.events['google_maps'].is_set());self.assertFalse(self.events['dgis'].is_set())
        for e in self.release.values():e.set()
        self.manager.join()
        self.assertFalse(self.manager.search_busy())
