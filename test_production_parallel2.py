"""Offline production-factory contract; only isolated scratch Stores."""
import json,threading,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import maps_reader as m
import server
from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
from maps_pacing import MapsPacing
from test_measured_speed import SETTINGS,seed
from test_cooperative_queue import ROOT,OTHER

class ProductionParallelTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.store=server.Store(Path(self.tmp.name));self.addCleanup(self.store.close)
  self.gatepatch=patch.object(m,'_MAPS_PACING',MapsPacing());self.gatepatch.start();self.addCleanup(self.gatepatch.stop)
 def reader(self,name='testonly-job',manager=None):
  return (manager or server.Manager(self.store)).reader_factory(self.store.path/'evidence'/name)
 def test_default_factory_real_reader_transport_two_shared_gate_and_job_isolation(self):
  manager=server.Manager(self.store)
  with patch.object(manager,'search_known',return_value={'org:old'}) as known:
   a=self.reader('a',manager);gate=m._MAPS_PACING;b=self.reader('b')
   self.assertEqual(a.prototype_workers,2)
   self.assertIsInstance(a.fetch.__self__,PrototypeTransport)
   self.assertEqual(a.fetch.__self__.workers,2)
   self.assertIsInstance(gate,PrototypeMapsPacing);self.assertEqual(gate.workers,2)
   self.assertIs(m._MAPS_PACING,gate)
   self.assertIsNot(a.fetch.__self__,b.fetch.__self__)
   self.assertEqual(a.fetch.__self__.evidence_dir,self.store.path/'evidence'/'a')
   self.assertEqual(b.fetch.__self__.evidence_dir,self.store.path/'evidence'/'b')
   self.assertEqual(a.sheets(),set());self.assertEqual(a.local_known(),{'org:old'});known.assert_called_once_with('a')
  self.assertEqual(m.Reader().prototype_workers,1)
 def test_custom_factory_is_not_wrapped_or_gate_changed(self):
  factory=lambda path:('TESTONLY',path)
  old=m._MAPS_PACING;manager=server.Manager(self.store,reader_factory=factory)
  self.assertIs(manager.reader_factory,factory);self.assertEqual(manager.reader_factory(Path('x')),('TESTONLY',Path('x')))
  self.assertIs(m._MAPS_PACING,old)

 def test_real_factory_reader_overlap_cancel_checkpoint_resume_without_duplicate_http(self):
  event=threading.Event();both=threading.Barrier(2);calls=[];lock=threading.Lock();owners=[]
  reader=self.reader();gate=m._MAPS_PACING
  def hop(http,url,started,maps):
   with lock:calls.append(url)
   if url==ROOT:return None,json.dumps([seed('101',0)])
   both.wait(timeout=4);event.set()
   return None,json.dumps([seed('201' if url==OTHER else '101')])
  settings=SETTINGS|dict(queries=['TESTONLY','OTHER'])
  with patch.object(m.SafeHTTP,'_hop',hop):
   first=reader.run(settings,lambda _:owners.append(threading.get_ident()),event)
   self.assertEqual(first['status'],'cancelled');self.assertEqual(gate.maximum,2);self.assertEqual(gate.active,0)
   cp=json.loads(json.dumps(first['checkpoint']))
   self.assertIn(OTHER,cp['sourcecache']);self.assertIn('101',cp['metricscache'])
   event.clear();out=self.reader().run(settings,lambda _:None,event,resume=cp)
  self.assertEqual([r['key'] for r in out['results']],['org:101'])
  self.assertEqual(len(calls),3);self.assertEqual(len(calls),len(set(calls)))
  self.assertEqual(set(owners),{threading.get_ident()})
  self.assertFalse(any(t.name.startswith('maps-prefetch') for t in threading.enumerate()))
 def test_real_manager_default_worker_finishes_with_unmodified_filters_and_no_network(self):
  manager=server.Manager(self.store);calls=[]
  def hop(http,url,started,maps):
   calls.append(url);return None,json.dumps([seed('101')])
  with patch.object(m.SafeHTTP,'_hop',hop):
   job=manager.start({'kind':'maps','settings':SETTINGS});manager.join()
  saved=self.store.get(job['id'])
  self.assertEqual(saved['status'],'completed');self.assertEqual([r['key'] for r in saved['results']],['org:101'])
  self.assertEqual(len(calls),len(set(calls)));self.assertEqual(saved['summary']['dedup']['mode'],'local')
 def test_source_block_retry_after_persists_across_readers_and_managers(self):
  a=self.reader('a');gate=m._MAPS_PACING;gate.block('TESTONLY source block','120')
  b=self.reader('b');self.assertIs(m._MAPS_PACING,gate)
  self.assertEqual(gate.retry_after,120)
  with patch.object(m.SafeHTTP,'_hop') as hop:
   for reader in (a,b):
    with self.assertRaises(m.p.Blocked):reader.fetch(ROOT)
   hop.assert_not_called()
 def test_gate_install_preserves_legacy_block_backoff_and_refuses_active_or_four(self):
  legacy=m._MAPS_PACING;legacy.failure();legacy.failure();legacy.block('TESTONLY old block','120')
  legacy.lock.acquire()
  try:
   with self.assertRaises(m.p.Unavailable):self.reader()
  finally:legacy.lock.release()
  self.assertIs(m._MAPS_PACING,legacy)
  self.reader();gate=m._MAPS_PACING
  for field in ('delay','failures','blocked','retry_after','retry_until'):
   self.assertEqual(getattr(gate,field),getattr(legacy,field))
  with patch.object(m,'_MAPS_PACING',PrototypeMapsPacing(4)):
   with self.assertRaises(ValueError):self.reader()
 def test_actual_transport_pinned_curl_flags_and_per_job_evidence(self):
  from types import SimpleNamespace
  import hashlib
  calls=[]
  def curl(args,**kwargs):
   calls.append(args)
   return SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 200 OK\r\n\r\nTESTONLY public')
  with patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',side_effect=curl),patch.object(m.p,'assert_page'):
   for name in ('a','b'):
    reader=self.reader(name);self.assertEqual(reader.fetch(ROOT),'TESTONLY public')
    key=hashlib.sha256(ROOT.encode()).hexdigest()[:20];path=reader.evidence_dir
    self.assertEqual((path/(key+'.html')).read_text(),'TESTONLY public')
    self.assertEqual(json.loads((path/(key+'.json')).read_text())['url'],ROOT)
  self.assertEqual(len(calls),2)
  for args in calls:
   self.assertIn('--resolve',args);self.assertIn('yandex.ru:443:77.88.55.55',args)
   self.assertEqual(args[args.index('--max-redirs')+1],'0');self.assertEqual(args[args.index('--noproxy')+1],'*')
   self.assertIn('--max-time',args);self.assertIn('--max-filesize',args);self.assertNotIn('-k',args)
 def test_private_dns_and_redirect_ssrf_fail_before_unsafe_curl(self):
  from types import SimpleNamespace
  reader=self.reader()
  private_dns=SimpleNamespace(returncode=0,stdout=b'["127.0.0.1"]')
  with patch.object(m.subprocess,'run',return_value=private_dns) as dns,patch.object(m,'public_doh_ips') as fallback:
   with self.assertRaises(m.p.Unavailable):reader.fetch(ROOT)
   self.assertEqual(dns.call_count,1);self.assertNotEqual(dns.call_args.args[0][0],'curl');fallback.assert_not_called()
  redirect=SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/private\r\n\r\n')
  with patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',return_value=redirect) as curl:
   with self.assertRaises(m.p.Unavailable):reader.fetch(ROOT)
   self.assertEqual(curl.call_count,1)

 def test_production_gate_trace_is_bounded_for_long_lived_process(self):
  self.reader();gate=m._MAPS_PACING
  for i in range(5000):gate.events.append({'event':'TESTONLY','at':i})
  self.assertLessEqual(len(gate.events),4096)
 def test_default_transport_site_redirect_destination_host_is_serialized(self):
  from concurrent.futures import ThreadPoolExecutor
  transport=self.reader().fetch.__self__;entered=threading.Event();waiting=threading.Event();release=threading.Event();calls=[]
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
   if m.p.domain(url)=='start.example':return 'https://same.example/redirected',None
   calls.append(url);entered.set();self.assertTrue(release.wait(3));return None,'public'
  with patch.object(m.SafeHTTP,'_hop',hop),ThreadPoolExecutor(2) as pool:
   a=pool.submit(transport.get,'https://same.example/a');self.assertTrue(entered.wait(2))
   b=pool.submit(transport.get,'https://start.example/b');self.assertTrue(waiting.wait(2));self.assertEqual(len(calls),1)
   release.set();self.assertEqual([a.result(),b.result()],['public','public'])

if __name__=='__main__':unittest.main()
