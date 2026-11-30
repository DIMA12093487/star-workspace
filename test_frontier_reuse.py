"""Offline SPEEDV3 proofs: production Reader, fresh fixture fetches only."""
import copy, importlib.util, json, threading, unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import maps_reader as m
from test_maps_reader import row as base_row

def row(oid):
 return base_row(oid)|{'title':'TESTONLY '+oid,'phones':[],'fullAddress':'Москва, TESTONLY '+oid}

NOW=datetime(2026,10,24,17,tzinfo=timezone.utc)

def settings(**kw):
 return m.validate_settings(dict(query='TESTONLY',city='Москва',limit=1,ranges_mode=True,until_target=True,finish_target=True,budget_seconds=10,branches_enabled=False,site_enabled=False,reviews_enabled=False,rating_max=4,**kw))

def fixture():
 s=settings(); root=m.discovery_sources('https://yandex.ru/maps/213/moscow/',['TESTONLY'],'Москва')[0][0]
 text=json.dumps([row('101')|{'ratingData':{'ratingValue':4.9,'reviewCount':10},'fullAddress':'Москва, TESTONLY'},row('100')|{'ratingData':{'ratingValue':3,'reviewCount':10},'fullAddress':'Москва, TESTONLY'}])+'<a href="?page=2">2</a><a href="?page=4">4</a>'
 out=m.Reader(fetch=lambda u:text,sheets=lambda:set()).run(s,lambda _:None,threading.Event())
 job=dict(id='a'*32,settings=s,status=out['status'],created_at=(NOW-timedelta(minutes=20)).isoformat(),finished_at=(NOW-timedelta(minutes=1)).isoformat(),summary=out['summary'],results=out['results'],progress=out['progress'])
 return job,out['checkpoint'],root

class FrontierReuse(unittest.TestCase):
 def plan(self,s,jobs,cps,now=NOW):
  self.assertIsNotNone(importlib.util.find_spec('frontier_reuse'),'missing warm-frontier planner')
  from frontier_reuse import plan_frontier
  return plan_frontier(s,jobs,lambda jid:copy.deepcopy(cps[jid]),now=now)
 def test_25_new_fresh_points_without_old_root_or_positive_cache(self):
  job,old,root=fixture(); before=copy.deepcopy((job,old)); s=job['settings']|{'limit':25}
  cp,info=self.plan(s,[job],{job['id']:old})
  self.assertIsNotNone(cp);self.assertTrue(info['enabled'])
  self.assertEqual(cp['acceptedresults'],[]);self.assertEqual(cp['seenorg'],[])
  self.assertEqual(cp['metricscache'],{});self.assertEqual(cp['sourcecache'],{})
  calls=[]
  fresh=json.dumps([row(str(n))|{'ratingData':{'ratingValue':3,'reviewCount':10},'fullAddress':'Москва, TESTONLY'} for n in range(100,127)])
  def fetch(url):
   calls.append(url);self.assertNotEqual(url,root,'old root unnecessarily fetched');return fresh
  out=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:{'org:100'}).run(s,lambda _:None,threading.Event(),resume=cp)
  self.assertEqual(out['status'],'completed');self.assertEqual(len(out['results']),25)
  self.assertNotIn('org:100',{r['key'] for r in out['results']})
  self.assertIn('org:101',{r['key'] for r in out['results']},'old negative identity must be rechecked fresh')
  self.assertEqual(calls,[root+'?page=2']);self.assertEqual(out['progress']['fetched'],1)
  self.assertEqual((job,old),before,'donor must remain byte-for-byte equivalent')

class WarmChain(FrontierReuse):
 def test_context_survives_reader_checkpoint_and_chain_expires(self):
  job,old,root=fixture();s=job['settings'];cp,_=self.plan(s,[job],{job['id']:old})
  text=json.dumps([row('200')|{'ratingData':{'ratingValue':3,'reviewCount':10},'fullAddress':'Москва, TESTONLY'}])+'<a href="?page=3">3</a>'
  out=m.Reader(fetch=lambda _:text,sheets=lambda:set()).run(s,lambda _:None,threading.Event(),resume=cp)
  self.assertEqual(out['checkpoint'].get('fresh_context'),cp['fresh_context'],'Reader must persist original context clock')
  later=copy.deepcopy(job);later.update(id='b'*32,created_at=(NOW-timedelta(minutes=1)).isoformat(),finished_at=NOW.isoformat(),results=out['results'],summary=out['summary'])
  nextcp,_=self.plan(s,[later],{later['id']:out['checkpoint']},now=NOW+timedelta(minutes=1))
  self.assertIsNotNone(nextcp);self.assertEqual(nextcp['fresh_context']['started_at'],job['created_at'])
  self.assertIn(root+'?page=4',[x[0] for x in nextcp['frontier']],'untouched anchor provenance must survive a warm chain')
  expired,info=self.plan(s,[later],{later['id']:out['checkpoint']},now=NOW+timedelta(minutes=41))
  self.assertIsNone(expired);self.assertEqual(info['reason'],'context_expired')

class ManagerWarm(unittest.TestCase):
 def test_default_manager_keeps_unproven_strategy_disabled(self):
  import tempfile,server
  job,old,root=fixture();now=datetime.now(timezone.utc)
  job.update(created_at=(now-timedelta(minutes=20)).isoformat(),finished_at=(now-timedelta(minutes=1)).isoformat())
  calls=[]
  def fetch(url):
   calls.append(url)
   return json.dumps([row('300')|{'ratingData':{'ratingValue':3,'reviewCount':10}}])
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=server.Store(tmp);manager=server.Manager(store,reader_factory=lambda path:m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:manager.search_known(path.name)))
   with store.lock,store.db:store._save(job|{'checkpoint':old})
   try:
    with patch('frontier_reuse.plan_frontier',wraps=__import__('frontier_reuse').plan_frontier) as planner:
     new=manager.start({'kind':'maps','settings':job['settings']});manager.join()
    self.assertEqual(calls,[root],'default must not use experimental warm continuation')
    planner.assert_not_called()
    saved=store.get(new['id']);self.assertEqual(saved['status'],'completed')
    self.assertFalse(saved['summary'].get('discovery_reuse',{}).get('enabled',False))
   finally:manager.close();store.close()
 def test_manager_plans_before_worker_and_preserves_public_summary(self):
  import tempfile,server
  from pathlib import Path
  from frontier_reuse import plan_frontier
  job,old,root=fixture();calls=[]
  text=json.dumps([row(str(n))|{'ratingData':{'ratingValue':3,'reviewCount':10},'fullAddress':'Москва, TESTONLY'} for n in range(100,127)])
  def fetch(url):calls.append(url);self.assertNotEqual(url,root);return text
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=server.Store(Path(tmp));manager=server.Manager(store,enable_frontier_reuse=True,reader_factory=lambda path:m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:manager.search_known(path.name)))
   with store.lock,store.db:store._save(job|{'checkpoint':old})
   before=store.get(job['id']);priorcp=store.get_checkpoint(job['id'])
   try:
    with patch('frontier_reuse.plan_frontier',side_effect=lambda s,j,l:plan_frontier(s,j,l,now=NOW)):
     new=manager.start({'kind':'maps','settings':job['settings']|{'limit':25}})
     manager.join()
    saved=store.get(new['id']);cp=store.get_checkpoint(new['id'])
    self.assertTrue(saved['summary'].get('discovery_reuse',{}).get('enabled'),'warm plan missing or erased by publish')
    self.assertEqual(saved['status'],'completed');self.assertEqual(len(saved['results']),25)
    self.assertNotIn('org:100',{r['key'] for r in saved['results']})
    self.assertEqual(calls,[root+'?page=2']);self.assertNotIn('checkpoint',json.dumps(store.jobs()))
    self.assertEqual(cp['fresh_context']['started_at'],job['created_at'])
    self.assertEqual(store.get(job['id']),before);self.assertEqual(store.get_checkpoint(job['id']),priorcp)
   finally:manager.close();store.close()
 def test_worker_start_failure_is_interrupted_not_running(self):
  import tempfile,server
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=server.Store(tmp);manager=server.Manager(store)
   try:
    with patch('server.threading.Thread') as thread:
     thread.return_value.start.side_effect=RuntimeError('TESTONLY no worker')
     with self.assertRaises(RuntimeError):manager.start({'kind':'maps','settings':settings()})
    self.assertEqual(len(store.jobs()),1);self.assertEqual(store.jobs()[0]['status'],'interrupted')
   finally:manager.close();store.close()
 def test_client_cannot_supply_donor_or_checkpoint(self):
  import tempfile,server
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=server.Store(tmp)
   try:
    for name in ('donor','checkpoint','discovery_reuse'):
     with self.assertRaises(ValueError):store.create({'kind':'maps','settings':settings(),name:{}})
    self.assertEqual(store.jobs(),[])
   finally:store.close()
 def test_plan_error_does_not_leave_orphan_running_job(self):
  import tempfile,server
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=server.Store(tmp);manager=server.Manager(store,enable_frontier_reuse=True)
   try:
    with patch('frontier_reuse.plan_frontier',side_effect=RuntimeError('TESTONLY planning failure')):
     with self.assertRaises(RuntimeError):manager.start({'kind':'maps','settings':settings()})
    self.assertEqual(store.jobs(),[])
   finally:manager.close();store.close()

class ReuseSafety(FrontierReuse):
 def test_missing_warm_context_cannot_renew_ttl(self):
  from search_checkpoint import seal_checkpoint
  job,cp,_=fixture();cp['warm_frontier']=True
  job['summary']['discovery_reuse']={'enabled':True,'context_started_at':job['created_at']}
  cp=seal_checkpoint(job['settings'],{k:v for k,v in cp.items() if k!='checksum'})
  warm,info=self.plan(job['settings'],[job],{job['id']:cp})
  self.assertIsNone(warm,'a missing inherited context is not a new cold context clock')
  self.assertEqual(info['reason'],'missing_warm_context')
 def test_incompatible_stale_blocked_partial_cancelled_and_corrupt_go_cold(self):
  job,cp,_=fixture();s=job['settings']
  for status in ('failed','partial','cancelled','interrupted','running'):
   newer=copy.deepcopy(job);newer.update(id='b'*32,status=status,created_at=NOW.isoformat())
   with self.subTest(status=status):
    result,info=self.plan(s,[job,newer],{job['id']:cp,newer['id']:cp})
    self.assertIsNone(result);self.assertEqual(info['reason'],'latest_matching_not_complete')
  self.assertIsNone(self.plan(s|{'rating_max':3},[job],{job['id']:cp})[0])
  self.assertIsNone(self.plan(s|{'phone_required':True},[job],{job['id']:cp})[0])
  self.assertIsNone(self.plan(s,[job],{job['id']:cp},now=NOW+timedelta(minutes=40))[0])
  broken=copy.deepcopy(cp);broken['seenorg']=[]
  result,info=self.plan(s,[job],{job['id']:broken});self.assertIsNone(result)
  self.assertEqual(info['reason'],'invalid_optional_donor')
  with self.assertRaises(ValueError):m.Reader().run(s,lambda _:None,threading.Event(),resume=broken)
 def test_only_anchored_https_scoped_urls_and_fallback_roots_are_used(self):
  from search_checkpoint import seal_checkpoint
  job,cp,root=fixture();seed=cp['frontier'][0][1]
  hostile=['http://yandex.ru'+root.split('yandex.ru')[1]+'?page=3','https://127.0.0.1/maps/search/x/?page=3','https://yandex.ru/maps/213/moscow/search/OTHER/?page=3',root+'?page=3&redirect=https://evil.com',root+'?page=999']
  for url in hostile:
   cp['frontier'].append([url,copy.deepcopy(seed),'TESTONLY'])
  cp['sourcecache'][root]['pagination']+=hostile[:-1]
  cp=seal_checkpoint(job['settings'],{k:v for k,v in cp.items() if k!='checksum'})
  result,info=self.plan(job['settings'],[job],{job['id']:cp})
  self.assertIsNone(result);self.assertEqual(info['reason'],'invalid_optional_donor')
  cp['frontier']=[x for x in cp['frontier'] if '127.0.0.1' not in x[0]]
  cp=seal_checkpoint(job['settings'],{k:v for k,v in cp.items() if k!='checksum'})
  warm,info=self.plan(job['settings'],[job],{job['id']:cp})
  self.assertEqual(info['observed_frontier_count'],2)
  self.assertEqual([x[0] for x in warm['frontier']],[root+'?page=2',root+'?page=4',root])
  self.assertEqual(warm['frontier'][-1][1]['strategy'],'fresh_recheck_fallback')
  for field in ('acceptedresults','seenorg','acceptedchains','pendingcandidates','fingerprints','reviewed_ids','enriched','discovery','rejected_samples'):
   self.assertEqual(warm[field],[],field)
  for field in ('observations','sourcecache','metricscache','network_sources','chain_cache','query_categories','rejection_counts','progress'):
   self.assertEqual(warm[field],{},field)
 def test_cancel_resume_keeps_fresh_batch_and_true_challenge_stops(self):
  job,old,root=fixture();s=job['settings']|{'limit':2};warm,_=self.plan(s,[job],{job['id']:old});event=threading.Event();calls=[]
  def fetch(url):
   calls.append(url);event.set();return json.dumps([row(str(n))|{'ratingData':{'ratingValue':3,'reviewCount':10}} for n in (200,201)])
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(s,lambda _:None,event,resume=warm)
  self.assertEqual(out['status'],'cancelled');event.clear()
  done=m.Reader(fetch=lambda u:self.fail('fresh batch refetched on resume'),sheets=lambda:set()).run(s,lambda _:None,event,resume=out['checkpoint'])
  self.assertEqual(len(done['results']),2);self.assertEqual(done['checkpoint']['fresh_context'],warm['fresh_context'])
  blocked=m.Reader(fetch=lambda _: '<div class="smartcaptcha">blocked</div>',sheets=lambda:set()).run(s,lambda _:None,event,resume=warm)
  self.assertEqual(blocked['summary']['reason'],'source_unavailable');self.assertEqual(blocked['progress']['fetched'],1)
  self.assertEqual(blocked['results'],[])
 def test_discarded_unvisited_refinement_can_be_generated_from_fresh_page(self):
  from search_checkpoint import seal_checkpoint
  from urllib.parse import quote
  job,old,root=fixture();s=job['settings'];street='TESTONLYstreet'
  target='https://yandex.ru/maps/213/moscow/search/'+quote('TESTONLY Москва '+street,safe='')+'/'
  old['frontier'].append([target,{'refinement':street,'source_url':root},'TESTONLY'])
  old['queuedURLs'].append(target);old['usedseeds'].append(['TESTONLY',m.p.norm(street)])
  old=seal_checkpoint(s,{k:v for k,v in old.items() if k!='checksum'})
  warm,info=self.plan(s,[job],{job['id']:old})
  self.assertTrue(info['enabled'])
  self.assertNotIn(target,warm['queuedURLs'],'dropped unvisited URL must not remain silently suppressed')
  self.assertNotIn(['TESTONLY',m.p.norm(street)],warm['usedseeds'])
  calls=[]
  def fetch(url):
   calls.append(url)
   return json.dumps([row('300' if url==target else '999')|{'fullAddress':'Москва, '+street+', 1','ratingData':{'ratingValue':3 if url==target else 4.9,'reviewCount':10}}])
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(s,lambda _:None,threading.Event(),resume=warm)
  self.assertEqual(out['status'],'completed');self.assertEqual(out['results'][0]['key'],'org:300')
  self.assertIn(target,calls)
 def test_exhausted_continuation_rechecks_original_root_fresh(self):
  job,old,root=fixture();s=job['settings'];warm,_=self.plan(s,[job],{job['id']:old});calls=[]
  def fetch(url):
   calls.append(url)
   return json.dumps([row('300')|{'ratingData':{'ratingValue':3,'reviewCount':10}}]) if url==root else json.dumps([row('999')|{'ratingData':{'ratingValue':4.9,'reviewCount':10}}])
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(s,lambda _:None,threading.Event(),resume=warm)
  self.assertEqual(out['status'],'completed');self.assertEqual(calls,[root+'?page=2',root+'?page=4',root])

class YieldPriority(FrontierReuse):
 def test_first_page_priority_uses_only_donor_past_yield(self):
  s=settings()|{'query':'LOW','queries':['LOW','HIGH']};roots=m.discovery_sources('https://yandex.ru/maps/213/moscow/',s['queries'],'Москва')
  def fetch(url):
   high='/HIGH%' in url
   return json.dumps([row('200' if high else '201')|{'ratingData':{'ratingValue':3 if high else 4.9,'reviewCount':10}}])+'<a href="?page=2">2</a>'
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(s,lambda _:None,threading.Event())
  job=dict(id='a'*32,settings=s,status=out['status'],created_at=(NOW-timedelta(minutes=20)).isoformat(),finished_at=(NOW-timedelta(minutes=1)).isoformat(),summary=out['summary'],results=out['results'])
  cp,info=self.plan(s,[job],{job['id']:out['checkpoint']})
  self.assertEqual(cp['frontier'][0][2],'HIGH','past observed yield should seed first continuation, not hardcoded niche')

if __name__=='__main__':unittest.main()
