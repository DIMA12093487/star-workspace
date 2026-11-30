"""TESTONLY fixtures; actual Reader coordinator, no live requests or Store."""
import json,re,threading,unittest
import maps_reader as m
from test_measured_speed import SETTINGS,seed
from test_cooperative_queue import ROOT,OTHER

class FourReaderTests(unittest.TestCase):
 def test_primary_finishes_first_is_not_evicted_by_three_late_frontiers(self):
  frontiers=[ROOT.replace('TESTONLY',q) for q in ('OTHER','THIRD','FOURTH')]
  barrier=threading.Barrier(4);primary_committed=threading.Event();calls=[]
  def fetch(url):
   calls.append(url)
   if url==ROOT:return json.dumps([seed('101',0)])
   barrier.wait(timeout=3)
   if url in frontiers:
    self.assertTrue(primary_committed.wait(3));return json.dumps([seed('201',5)])
   return json.dumps([seed('101')])
  def emit(v):
   if '101' in v.get('checkpoint',{}).get('metricscache',{}):primary_committed.set()
  out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=4).run(SETTINGS|dict(queries=['TESTONLY','OTHER','THIRD','FOURTH']),emit,threading.Event())
  self.assertEqual([r['key'] for r in out['results']],['org:101']);self.assertEqual(len(calls),5)

 def test_cancel_retains_all_four_late_outcomes_and_duplicate_frontier_json_resume(self):
  from search_checkpoint import seal_checkpoint
  event=threading.Event();calls=[]
  settings=SETTINGS|dict(queries=['TESTONLY','OTHER','THIRD','FOURTH'])
  def bootstrap_emit(v):
   if v.get('checkpoint',{}).get('observations'):event.set()
  bootstrap=m.Reader(fetch=lambda _:json.dumps([seed('101',0)]),sheets=lambda:set()).run(settings,bootstrap_emit,event)
  cp=bootstrap['checkpoint'];frontiers=[x[0] for x in cp['frontier']]
  self.assertEqual(len(frontiers),3)
  cp['frontier'].append(cp['frontier'][0]);cp.pop('checksum');cp=seal_checkpoint(m.validate_settings(settings),cp)
  event.clear();barrier=threading.Barrier(4,action=event.set)
  def fetch(url):
   calls.append(url);barrier.wait(timeout=3)
   return json.dumps([seed('101')]) if url not in frontiers else json.dumps([seed('201')])
  reader=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=4)
  first=reader.run(settings,lambda _:None,event,resume=json.loads(json.dumps(cp)))
  self.assertEqual(first['status'],'cancelled');self.assertEqual(len(calls),4);self.assertEqual(len(set(calls)),4)
  cp=json.loads(json.dumps(first['checkpoint']))
  self.assertTrue(set(frontiers)<=set(cp['sourcecache']));self.assertIn('101',cp['metricscache'])
  event.clear();out=reader.run(settings,lambda _:None,event,resume=cp)
  self.assertEqual([r['key'] for r in out['results']],['org:101']);self.assertEqual(len(calls),4)
  self.assertFalse(any(t.name.startswith('maps-prefetch') for t in threading.enumerate()))

 def test_four_reader_block_drains_other_three_successes_before_exit(self):
  barrier=threading.Barrier(4);frontiers=[ROOT.replace('TESTONLY',q) for q in ('OTHER','THIRD','FOURTH')];calls=[]
  def fetch(url):
   calls.append(url)
   if url==ROOT:return json.dumps([seed('101',0)])
   barrier.wait(timeout=3)
   if url==OTHER:raise m.p.Blocked('TESTONLY shared block')
   return json.dumps([seed('201',5)]) if url in frontiers else json.dumps([seed('101')])
  out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=4).run(SETTINGS|dict(queries=['TESTONLY','OTHER','THIRD','FOURTH']),lambda _:None,threading.Event())
  self.assertEqual(out['summary']['reason'],'source_unavailable');self.assertEqual(out['results'],[])
  self.assertIn('101',out['checkpoint']['metricscache']);self.assertEqual(len(calls),5)
  self.assertTrue(set(frontiers[1:])<=set(out['checkpoint']['sourcecache']))
  self.assertTrue(any(e.get('phase')=='prototype_prefetch' for e in out['errors']))
  self.assertFalse(any(t.name.startswith('maps-prefetch') for t in threading.enumerate()))

 def test_tail_backpressure_prevents_four_slot_speculative_admission(self):
  event=threading.Event();settings=SETTINGS|dict(queries=['TESTONLY','OTHER','THIRD','FOURTH'],limit=200)
  def emit(v):
   if v.get('checkpoint',{}).get('observations'):event.set()
  first=m.Reader(fetch=lambda _:json.dumps([seed(str(n),0) for n in range(1000,1200)]),sheets=lambda:set(),prototype_workers=4).run(settings,emit,event)
  cp=json.loads(json.dumps(first['checkpoint']));self.assertTrue(cp['candidate_tail']);self.assertEqual(len(cp['pendingcandidates']),128)
  event.clear();calls=[]
  def fetch(url):
   calls.append(url);self.assertIn('/org/',url);event.set();return json.dumps([seed(re.search(r'/([0-9]+)/',url)[1])])
  out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=4).run(settings,lambda _:None,event,resume=cp)
  self.assertEqual(len(calls),1);self.assertEqual(out['status'],'cancelled');self.assertTrue(out['checkpoint']['candidate_tail'])

 def test_four_actual_inflight_unique_frontiers_commit_while_consumer_pending(self):
  frontiers=[ROOT.replace('TESTONLY',q) for q in ('OTHER','THIRD','FOURTH')]
  barrier=threading.Barrier(4);committed=threading.Event();calls=[];owners=[];lock=threading.Lock();active=0;maximum=0
  coordinator=threading.get_ident()
  def fetch(url):
   nonlocal active,maximum
   with lock:calls.append(url);active+=1;maximum=max(maximum,active)
   try:
    if url==ROOT:return json.dumps([seed('101',0)])
    barrier.wait(timeout=3)
    if url in frontiers:return json.dumps([seed(str(201+frontiers.index(url)),5)])
    self.assertTrue(committed.wait(3),'frontier commit blocked on consumer');return json.dumps([seed('101')])
   finally:
    with lock:active-=1
  def emit(v):
   owners.append(threading.get_ident())
   if v['progress']['candidates']>=4:committed.set()
  out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=4).run(SETTINGS|dict(queries=['TESTONLY','OTHER','THIRD','FOURTH']),emit,threading.Event())
  self.assertEqual(maximum,4);self.assertEqual(active,0);self.assertEqual(len(calls),len(set(calls)))
  self.assertEqual([r['key'] for r in out['results']],['org:101']);self.assertEqual(set(owners),{coordinator})
  self.assertTrue(set(frontiers)<=set(out['checkpoint']['sourcecache']))
  self.assertFalse(any(t.name.startswith('maps-prefetch') for t in threading.enumerate()))

class FourTransportTests(unittest.TestCase):
 def test_four_real_curl_starts_after_dns_barrier_keep_spacing_and_capacity(self):
  import time
  from unittest.mock import patch
  from concurrent.futures import ThreadPoolExecutor
  from types import SimpleNamespace
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  gate=PrototypeMapsPacing(4);transport=PrototypeTransport(workers=4)
  dns=threading.Barrier(4);release=threading.Event();starts=[];lock=threading.Lock();active=0;maximum=0
  def resolve(*args):dns.wait(timeout=5);return ['77.88.55.55']
  def curl(*args,**kwargs):
   nonlocal active,maximum
   with lock:
    starts.append(time.monotonic());active+=1;maximum=max(maximum,active)
    if active==4:release.set()
   try:
    self.assertTrue(release.wait(5));return SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 200 OK\r\n\r\npublic')
   finally:
    with lock:active-=1
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m,'resolve_public',side_effect=resolve),patch.object(m.subprocess,'run',side_effect=curl),patch.object(m.p,'assert_page'),ThreadPoolExecutor(4) as pool:
   fs=[pool.submit(transport.get,'https://yandex.ru/maps/?id='+str(i)) for i in range(4)]
   [f.result(timeout=10) for f in fs]
  self.assertEqual(maximum,4);self.assertEqual(gate.active,0)
  self.assertGreaterEqual(min(b-a for a,b in zip(starts,starts[1:])),.49)

 def test_four_block_latch_stops_fifth_dispatch_and_drains_inflight(self):
  from unittest.mock import patch
  from concurrent.futures import ThreadPoolExecutor
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  gate=PrototypeMapsPacing(4);transport=PrototypeTransport(workers=4);barrier=threading.Barrier(4);blocked=threading.Event();calls=[]
  def hop(http,url,started,maps):
   calls.append(url);barrier.wait(timeout=5)
   if url.endswith('0'):
    gate.block('TESTONLY 429','120');blocked.set();raise m.p.Blocked('TESTONLY 429')
   self.assertTrue(blocked.wait(3));return None,'public'
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m.SafeHTTP,'_hop',hop),ThreadPoolExecutor(5) as pool:
   fs=[pool.submit(transport.get,'https://yandex.ru/maps/?id='+str(i)) for i in range(5)]
   outcomes=[]
   for f in fs:
    try:outcomes.append(f.result(timeout=10))
    except m.p.Blocked:outcomes.append('blocked')
  self.assertEqual(len(calls),4);self.assertEqual(outcomes.count('blocked'),2)
  self.assertEqual(gate.active,0);self.assertEqual(gate.retry_after,120)

 def test_caps_are_explicit_validated_and_mismatch_fails_closed(self):
  from unittest.mock import patch
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  self.assertEqual(PrototypeTransport().workers,1)
  for invalid in (0,3,5,True,2.0,'4'):
   for constructor in (PrototypeMapsPacing,PrototypeTransport):
    with self.assertRaises(ValueError):constructor(workers=invalid)
   with self.assertRaises(ValueError):m.Reader(fetch=lambda _:None,prototype_workers=invalid)
  with self.assertRaises(ValueError):m.Reader(prototype_workers=4)
  transport=PrototypeTransport(workers=4)
  with patch.object(m,'_MAPS_PACING',PrototypeMapsPacing(2)),patch.object(m.SafeHTTP,'get') as http:
   with self.assertRaises(ValueError):transport.get('https://yandex.ru/maps/')
   http.assert_not_called()
  with self.assertRaises(ValueError):m.Reader(fetch=transport.get,prototype_workers=2)

class BenchmarkArgsTests(unittest.TestCase):
 def test_default_command_and_explicit_two_four_comparison(self):
  import benchmark_parallel_readonly as b
  self.assertEqual(b.parse_args([]).workers,[1,2])
  self.assertEqual(b.parse_args(['--workers','2','4']).workers,[2,4])
  import contextlib,io
  for argv in (['--workers','3','4'],['--workers','4','4']):
   with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):b.parse_args(argv)

class ParallelReaderTests(unittest.TestCase):
 def test_frontier_commits_while_detail_pending_max_two_and_no_duplicate(self):
  detail_started=threading.Event();producer_committed=threading.Event();calls=[];lock=threading.Lock();active=0;maximum=0;owners=[]
  coordinator=threading.get_ident()
  def fetch(url):
   nonlocal active,maximum
   with lock: calls.append(url);active+=1;maximum=max(maximum,active)
   try:
    if url==ROOT:return json.dumps([seed('101',0)])
    if url==OTHER:
     self.assertTrue(detail_started.wait(2));return json.dumps([seed('201',5)])
    detail_started.set();self.assertTrue(producer_committed.wait(2),'producer cannot progress during detail I/O');return json.dumps([seed('101')])
   finally:
    with lock:active-=1
  def emit(v):
   owners.append(threading.get_ident())
   if v['progress']['candidates']>=2:producer_committed.set()
  from unittest.mock import patch
  actual_parse=m.parse_businesses;actual_metrics=m.detail_metrics
  def trace_parse(*args,**kw):owners.append(threading.get_ident());return actual_parse(*args,**kw)
  def trace_metrics(*args,**kw):owners.append(threading.get_ident());return actual_metrics(*args,**kw)
  with patch.object(m,'parse_businesses',side_effect=trace_parse),patch.object(m,'detail_metrics',side_effect=trace_metrics):
   out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),emit,threading.Event())
  self.assertEqual(maximum,2);self.assertEqual(active,0);self.assertEqual(len(calls),len(set(calls)));self.assertEqual(set(owners),{coordinator})
  self.assertEqual([r['key'] for r in out['results']],['org:101']);self.assertIn('201',out['checkpoint']['observations'])

 def test_cancel_drains_late_frontier_and_json_resume_without_refetch_or_extra_accept(self):
  event=threading.Event();late=threading.Event();other_started=threading.Event();calls=[];active=0;lock=threading.Lock()
  def fetch(url):
   nonlocal active
   with lock:calls.append(url);active+=1
   try:
    if url==ROOT:return json.dumps([seed('101',0)])
    if url==OTHER:
     other_started.set();self.assertTrue(late.wait(2));return json.dumps([seed('201')])
    self.assertTrue(other_started.wait(2));event.set();late.set();return json.dumps([seed('101')])
   finally:
    with lock:active-=1
  settings=SETTINGS|dict(queries=['TESTONLY','OTHER'])
  reader=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2)
  first=reader.run(settings,lambda _:None,event)
  self.assertEqual(first['status'],'cancelled');self.assertEqual(active,0)
  cp=json.loads(json.dumps(first['checkpoint']))
  self.assertIn(OTHER,cp['sourcecache']);self.assertIn('101',cp['metricscache'])
  event.clear();out=reader.run(settings,lambda _:None,event,resume=cp)
  self.assertEqual([r['key'] for r in out['results']],['org:101'])
  self.assertEqual(len(calls),len(set(calls)));self.assertEqual(len(calls),3)
  self.assertEqual(active,0)

 def test_prefetch_error_surfaces_and_primary_is_committed_before_block_exit(self):
  entered=threading.Event();block=threading.Event();calls=[]
  def fetch(url):
   calls.append(url)
   if url==ROOT:return json.dumps([seed('101',0)])
   if url==OTHER:
    self.assertTrue(entered.wait(2));block.set();raise m.p.Blocked('TESTONLY shared block')
   entered.set();self.assertTrue(block.wait(2));return json.dumps([seed('101')])
  out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),lambda _:None,threading.Event())
  self.assertEqual(out['summary']['reason'],'source_unavailable');self.assertEqual(out['results'],[])
  self.assertIn('101',out['checkpoint']['metricscache']);self.assertEqual(len(calls),3)
  self.assertTrue(any(e.get('phase')=='prototype_prefetch' for e in out['errors']))

 def test_unavailable_prefetch_is_reported_and_removed_without_automatic_retry(self):
  calls=[]
  def fetch(url):
   calls.append(url)
   if url==ROOT:return json.dumps([seed('101',0)])
   if url==OTHER:raise m.p.Unavailable('TESTONLY unavailable')
   return json.dumps([seed('101')])
  out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),lambda _:None,threading.Event())
  self.assertEqual([r['key'] for r in out['results']],['org:101'])
  self.assertTrue(out['errors']);self.assertEqual(calls.count(OTHER),1)
  self.assertNotIn(OTHER,[x[0] for x in out['checkpoint']['frontier']])
  self.assertTrue(any(r['url']==OTHER and r['status']=='unavailable' for r in out['summary']['discovery']))

 def test_resume_keeps_prior_accept_and_drains_detail_without_duplicate_accept(self):
  event=threading.Event();calls=[]
  def fetch(url):
   calls.append(url)
   if url==ROOT:return json.dumps([seed('101'),seed('102',0)])
   if url==OTHER:return json.dumps([seed('201')])
   event.set();return json.dumps([seed('102')])
  settings=SETTINGS|dict(queries=['TESTONLY','OTHER'],limit=2)
  reader=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2)
  first=reader.run(settings,lambda _:None,event)
  self.assertEqual([r['key'] for r in first['results']],['org:101'])
  event.clear();out=reader.run(settings,lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
  self.assertEqual([r['key'] for r in out['results']],['org:101','org:102'])
  self.assertEqual(len(calls),len(set(calls)))

 def test_known_dedup_and_contact_rating_filters_unchanged_in_both_modes(self):
  for workers in (1,2,4):
   with self.subTest(workers=workers):
    calls=[]
    def fetch(url):
     calls.append(url)
     if url==ROOT:return json.dumps([seed('101',0),seed('102',0)])
     if url==OTHER:return json.dumps([seed('201',5)])
     self.assertNotIn('/101/',url)
     if '/org/' in url:return json.dumps([seed('102')])
     self.fail('unobserved request '+url)
    out=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:{'org:101'},prototype_workers=workers).run(SETTINGS|dict(queries=['TESTONLY','OTHER'],contact_filters_version=1,phone_required=True),lambda _:None,threading.Event())
    self.assertEqual([r['key'] for r in out['results']],['org:102'])
    self.assertEqual(out['summary']['rejection_counts'].get('already_known'),1)
    self.assertLessEqual(len(out['results']),1)

 def test_cancel_before_second_worker_dispatch_does_not_fetch_reserved_url(self):
  import concurrent.futures
  from unittest.mock import patch
  real_pool=concurrent.futures.ThreadPoolExecutor;event=threading.Event();calls=[]
  class FirstFinishesBeforeSecondSubmit(real_pool):
   def submit(pool,*args,**kwargs):
    f=super().submit(*args,**kwargs)
    if not hasattr(pool,'first_owned'):
     pool.first_owned=True;f.result(timeout=2)
    return f
  def fetch(url):
   calls.append(url)
   if url==ROOT:return json.dumps([seed('101',0)])
   self.assertNotEqual(url,OTHER);event.set();return json.dumps([seed('101')])
  with patch.object(concurrent.futures,'ThreadPoolExecutor',FirstFinishesBeforeSecondSubmit):
   out=m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),lambda _:None,event)
  self.assertEqual(out['status'],'cancelled');self.assertEqual(len(calls),2)
  self.assertIn('101',out['checkpoint']['metricscache']);self.assertNotIn(OTHER,out['checkpoint']['sourcecache'])

class ParallelGateTests(unittest.TestCase):
 def test_real_safehttp_hops_overlap_two_with_shared_half_second_spacing(self):
  import time
  from unittest.mock import patch
  from concurrent.futures import ThreadPoolExecutor
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  entered=threading.Event();release=threading.Event();starts=[];lock=threading.Lock();active=0;maximum=0
  def hop(http,url,started,maps):
   nonlocal active,maximum
   with lock:
    active+=1;maximum=max(maximum,active);starts.append(time.monotonic())
    if len(starts)==2:entered.set();release.set()
   try:self.assertTrue(release.wait(3));return None,'public'
   finally:
    with lock:active-=1
  gate=PrototypeMapsPacing(workers=2);transport=PrototypeTransport(workers=2)
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m.SafeHTTP,'_hop',hop),ThreadPoolExecutor(3) as pool:
   fs=[pool.submit(transport.get,'https://yandex.ru/maps/?id='+str(i)) for i in range(3)]
   self.assertTrue(entered.wait(3));[f.result() for f in fs]
  self.assertEqual(maximum,2);self.assertGreaterEqual(min(b-a for a,b in zip(starts,starts[1:])),.49)
  self.assertEqual(gate.active,0)

 def test_block_wakes_waiters_and_no_new_safehttp_dispatch(self):
  import time
  from unittest.mock import patch
  from concurrent.futures import ThreadPoolExecutor
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  gate=PrototypeMapsPacing(2);transport=PrototypeTransport(workers=2);calls=[];both=threading.Event()
  def hop(http,url,started,maps):
   calls.append(url)
   if len(calls)==2:both.set()
   self.assertTrue(both.wait(3))
   if url.endswith('0'):
    gate.block('TESTONLY 429','120');raise m.p.Blocked('TESTONLY 429')
   return None,'public'
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m.SafeHTTP,'_hop',hop),ThreadPoolExecutor(3) as pool:
   fs=[pool.submit(transport.get,'https://yandex.ru/maps/?id='+str(i)) for i in range(3)]
   outcomes=[]
   for f in fs:
    try:outcomes.append(f.result())
    except m.p.Blocked:outcomes.append('blocked')
  self.assertEqual(len(calls),2);self.assertEqual(outcomes.count('blocked'),2);self.assertEqual(gate.active,0);self.assertEqual(gate.retry_after,120)

 def test_unexpected_worker_error_surfaces_after_all_workers_join(self):
  entered=threading.Event();otherdone=threading.Event();snapshots=[]
  def fetch(url):
   if url==ROOT:return json.dumps([seed('101',0)])
   if url==OTHER:
    self.assertTrue(entered.wait(2));otherdone.set();return json.dumps([seed('201')])
   entered.set();self.assertTrue(otherdone.wait(2));raise RuntimeError('TESTONLY transport defect')
  with self.assertRaisesRegex(RuntimeError,'transport defect'):
   m.Reader(fetch=fetch,sheets=lambda:set(),prototype_workers=2).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),snapshots.append,threading.Event())
  self.assertTrue(otherdone.is_set());self.assertTrue(any(OTHER in v.get('checkpoint',{}).get('sourcecache',{}) for v in snapshots))
  self.assertFalse(any(t.name.startswith('maps-prefetch') for t in threading.enumerate()))

 def test_actual_curl_starts_stay_spaced_when_dns_completes_together(self):
  import time
  from unittest.mock import patch
  from concurrent.futures import ThreadPoolExecutor
  from types import SimpleNamespace
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  gate=PrototypeMapsPacing(2);transport=PrototypeTransport(workers=2);dns_barrier=threading.Barrier(2);release=threading.Event();starts=[];lock=threading.Lock()
  def resolve(*args):dns_barrier.wait(timeout=3);return ['77.88.55.55']
  def curl(*args,**kwargs):
   with lock:
    starts.append(time.monotonic())
    if len(starts)==2:release.set()
   self.assertTrue(release.wait(3));return SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 200 OK\r\n\r\npublic')
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m,'resolve_public',side_effect=resolve),patch.object(m.subprocess,'run',side_effect=curl),patch.object(m.p,'assert_page'),ThreadPoolExecutor(2) as pool:
   fs=[pool.submit(transport.get,'https://yandex.ru/maps/?id='+str(i)) for i in range(2)]
   [f.result() for f in fs]
  self.assertGreaterEqual(starts[1]-starts[0],.49)

 def test_site_origins_are_serialized_per_host_but_distinct_hosts_can_overlap(self):
  from unittest.mock import patch
  from concurrent.futures import ThreadPoolExecutor
  from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
  gate=PrototypeMapsPacing(2);transport=PrototypeTransport(workers=2);entered=threading.Event();waiting=threading.Event();release=threading.Event();calls=[]
  class AttemptLock:
   def __init__(owner):owner.inner=threading.Lock();owner.mutex=threading.Lock();owner.attempts=0
   def acquire(owner,**kw):
    with owner.mutex:
     owner.attempts+=1
     if owner.attempts==2:waiting.set()
    return owner.inner.acquire(**kw)
   def release(owner):owner.inner.release()
  transport.hosts['same.example']=AttemptLock()
  def hop(http,url,started,maps):
   calls.append(url);entered.set();self.assertTrue(release.wait(3));return None,'public'
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m.SafeHTTP,'_hop',hop),ThreadPoolExecutor(2) as pool:
   a=pool.submit(transport.get,'https://same.example/a');self.assertTrue(entered.wait(2))
   b=pool.submit(transport.get,'https://same.example/b');self.assertTrue(waiting.wait(2));self.assertEqual(len(calls),1)
   release.set();a.result();b.result()
  barrier=threading.Barrier(2)
  def distinct(http,url,started,maps):barrier.wait(timeout=2);return None,'public'
  with patch.object(m,'_MAPS_PACING',gate),patch.object(m.SafeHTTP,'_hop',distinct),ThreadPoolExecutor(2) as pool:
   fs=[pool.submit(transport.get,u) for u in ('https://one.example/','https://two.example/')]
   self.assertEqual([f.result() for f in fs],['public','public'])

if __name__=='__main__':unittest.main()
