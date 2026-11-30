"""Read-only bounded LIVE Reader slice comparison, never a production job.

Command: <Hermes venv python> benchmark_parallel_readonly.py
Optional: --workers 2 4. One fresh bootstrap + max(workers) URL hops per arm when
available. Maximum 16 Maps hops TOTAL, 105s admission + <=15s HTTP drain.
Historical frozen known set is a diagnostic control, NOT a fresh lead search.
"""
import argparse,hashlib,json,pathlib,sqlite3,threading,time
from collections import Counter
from urllib.parse import quote
from unittest.mock import patch
import maps_reader as m
from parallel_prefetch import PrototypeMapsPacing,PrototypeTransport
from search_checkpoint import seal_checkpoint
ROOT=pathlib.Path(__file__).resolve().parent
SCRATCH=pathlib.Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
FROZEN=SCRATCH/'latest-speed-frozen.json'
DB=ROOT/'.runtime/workspace.sqlite3'

def read_db():return sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)
def idle():
 with read_db() as db:
  jobs=[json.loads(row[0]) for row in db.execute('SELECT data FROM jobs')]
 return not any(j.get('status') in ('running','queued','cancelling','stopping') for j in jobs)
def state_hashes():
 with read_db() as db:
  return {table:hashlib.sha256(json.dumps(sorted(db.execute('SELECT * FROM '+table).fetchall(),key=repr),ensure_ascii=False).encode()).hexdigest() for table in ('jobs','leads','local_accepted_identities','local_identity_meta','local_identity_jobs')}
def parse_args(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--workers',type=int,nargs=2,choices=(1,2,4),default=[1,2],metavar=('BASE','COMPARE'))
 args=parser.parse_args(argv)
 if args.workers[0]>=args.workers[1]:parser.error('workers must be two increasing distinct capacities')
 return args
def main(argv=None):
 args=parse_args(argv)
 destination=SCRATCH/('parallel-reader-live-'+str(time.time_ns()));destination.mkdir()
 original=state_hashes();frozen=json.loads(FROZEN.read_text(encoding='utf-8'));settings=m.validate_settings(frozen['settings']);known=set(frozen['known'])
 with read_db() as db:current_known={r[0] for r in db.execute('SELECT DISTINCT identity FROM local_accepted_identities')}
 start=time.monotonic();deadline=start+105;all_requests=[];gate=PrototypeMapsPacing(1);guard=threading.RLock();stop=threading.Event();arms=[]
 proof=dict(scope='LIVE bounded Reader acquisition slice, NOT full goal or production leads',frozen_source=str(FROZEN),settings=settings,known_count=len(known),known_sha256=hashlib.sha256(json.dumps(sorted(known)).encode()).hexdigest(),actual_local_index_count=len(current_known),historical_known_not_new_leads=True,bounds=dict(max_maps_hops=16,max_total_seconds=120,admission_seconds=105),arms=arms)
 def admission():
  if time.monotonic()>=deadline or len([e for e in gate.events if e['event']=='start'])>=16 or not idle():
   stop.set();raise m.p.Stopped('diagnostic bound or production became active')
 gate.admission=admission
 def monitor():
  while not stop.wait(.1):
   if time.monotonic()>=deadline or not idle():stop.set();return
 monitor_thread=threading.Thread(target=monitor,name='readonly-production-idle-watch');monitor_thread.start()
 def fetcher(transport,allowed=None):
  def fetch(url):
   if stop.is_set():raise m.p.Stopped('diagnostic stop')
   admission()
   if allowed is not None and url not in allowed:raise m.p.Stopped('fixed observed workload complete: next URL not admitted')
   row=dict(url=url,start=time.monotonic()-start,thread=threading.get_ident())
   try:
    text=transport.get(url);row['outcome']='ok';return text
   except BaseException as exc:row.update(outcome=type(exc).__name__,error=str(exc));raise
   finally:
    row['end']=time.monotonic()-start
    with guard:all_requests.append(row)
  return fetch
 try:
  if not idle():raise m.p.Stopped('production active: no diagnostic network allowed')
  with patch.object(m,'_MAPS_PACING',gate):
   # One fresh page seeds the SAME observed candidate/frontier for both arms.
   bootstrap_cancel=threading.Event();bootstrap_transport=PrototypeTransport(destination/'bootstrap-evidence')
   def bootstrap_emit(v):
    if v.get('checkpoint',{}).get('observations'):bootstrap_cancel.set()
   bootstrap=m.Reader(fetch=fetcher(bootstrap_transport),sheets=lambda:set(),local_known=lambda:known.copy()).run(settings,bootstrap_emit,bootstrap_cancel)
   (destination/'bootstrap.json').write_text(json.dumps(bootstrap,ensure_ascii=False),encoding='utf-8')
   if gate.blocked:raise m.p.Blocked(gate.blocked)
   cp=bootstrap['checkpoint'];observations=cp['observations'];counts=Counter(str((r.get('chain') or {}).get('id','')) for r in observations.values())
   candidates=[r for r in cp['pendingcandidates']+cp.get('candidate_tail',[]) if (r.get('chain') or {}).get('id') and counts[str(r['chain']['id'])]<settings['branches_min'] and 'chain:'+str(r['chain']['id']) not in known and 'org:'+r['id'] not in known and m.is_in_scope(r['address'],settings['city'],settings['include_moscow_region']) and r['status'] in ('open','operating')]
   if not candidates:raise m.p.Stopped('fresh bootstrap has no suitable bounded network-verification candidate')
   chosen=candidates[0];root='https://yandex.ru/maps/213/moscow/';primary=root+'search/'+quote(chosen['name'])+'/'
   frontiers=[];reserved={primary}
   for item in cp['frontier']:
    if item[0] not in reserved and item[0] not in cp['sourcecache']:
     frontiers.append(item);reserved.add(item[0])
    if len(frontiers)==max(args.workers)-1:break
   if len(frontiers)!=max(args.workers)-1:raise m.p.Stopped('fresh source has insufficient unique existing frontier for requested window')
   urls=[primary]+[item[0] for item in frontiers];proof['fixed_observed_urls']=urls;proof['admitted_org']=chosen['id']
   # Narrow scheduling only, without changing any filter or known identities.
   cp.update(pendingcandidates=[chosen],candidate_tail=[],frontier=frontiers,cooperative_queue=dict(slots=3,picks=0))
   cp.pop('checksum',None);cp=seal_checkpoint(settings,cp)
   (destination/'common-input-checkpoint.json').write_text(json.dumps(cp,ensure_ascii=False),encoding='utf-8')
   for workers in args.workers:
    if stop.is_set() or gate.blocked:break
    admission();gate.workers=workers;before_events=len(gate.events);before_requests=len(all_requests);cancel=threading.Event();arm_start=time.monotonic();snapshots=[]
    def emit(v):
     snapshots.append(dict(at=time.monotonic()-arm_start,**v['progress']))
     if stop.is_set() or all(u in v.get('checkpoint',{}).get('sourcecache',{}) for u in urls):cancel.set()
    transport=PrototypeTransport(destination/('workers-'+str(workers)+'-evidence'),workers=workers)
    out=m.Reader(fetch=fetcher(transport,set(urls)),sheets=lambda:set(),local_known=lambda:known.copy(),prototype_workers=workers).run(settings,emit,cancel,resume=cp)
    elapsed=time.monotonic()-arm_start;requests=all_requests[before_requests:];events=gate.events[before_events:]
    parsed={r['id'] for u in urls for r in out['checkpoint']['sourcecache'].get(u,{}).get('rows',[])}
    before_ids=set(observations);new_ids=parsed-before_ids
    # Legacy reviewed is a started-review identity count. Completed verdicts
    # are separately measured; no in-flight review is counted as completed.
    completed=out['progress']['rejected']+len(out['results'])-cp['progress'].get('rejected',0)-len(cp['acceptedresults'])
    # Gate slots include DNS and pacing waits; independently reconstruct actual
    # HTTP overlap from post-DNS starts and slot finishes. Do not call slots
    # four simultaneous HTTP requests when dispatch spacing prevents it.
    actual_active=set();actual_maximum=0
    for event in events:
     if event['event']=='http_start':actual_active.add(event['thread']);actual_maximum=max(actual_maximum,len(actual_active))
     elif event['event']=='finish':actual_active.discard(event['thread'])
    arm=dict(workers=workers,wall_seconds=elapsed,request_count=len(requests),maps_hops=sum(e['event']=='start' for e in events),max_inflight=max([e['active'] for e in events]+[0]),max_actual_http_inflight=actual_maximum,requests=requests,gate_events=events,completed_same_urls=all(u in out['checkpoint']['sourcecache'] for u in urls),unique_decoded_ids=sorted(parsed),fresh_unique_decoded=len(new_ids),fresh_discovered_progress=out['progress']['candidates']-cp['progress']['candidates'],reviewed_started=out['progress'].get('reviewed',0)-cp['progress'].get('reviewed',0),reviewed_completed_verdicts=completed,accepted=len(out['results']),errors=out['errors'],reason=out['summary']['reason'])
    arms.append(arm)
    (destination/('workers-'+str(workers)+'-result.json')).write_text(json.dumps(dict(result=out,snapshots=snapshots),ensure_ascii=False),encoding='utf-8')
    if gate.blocked:break
 except BaseException as exc:proof['stop']=dict(error=type(exc).__name__,message=str(exc))
 finally:
  stop.set();monitor_thread.join(timeout=2)
  proof.update(wall_seconds=time.monotonic()-start,all_requests=all_requests,gate_events=gate.events,gate_active=gate.active,shared_block=gate.blocked,production_tables_unchanged=state_hashes()==original,production_hashes_before=original,monitor_joined=not monitor_thread.is_alive(),proof_path=str(destination/'proof.json'))
  if len(arms)==2:
   a,b=arms;proof['comparison']=dict(same_completed_url_workload=a['completed_same_urls'] and b['completed_same_urls'] and {r['url'] for r in a['requests']}=={r['url'] for r in b['requests']},same_decoded_id_set=a['unique_decoded_ids']==b['unique_decoded_ids'],baseline_to_comparison_wall_ratio=a['wall_seconds']/b['wall_seconds'],full_target_speedup_proven=False,qualification_throughput_gain_proven=False)
  (destination/'proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps({k:v for k,v in proof.items() if k not in ('production_hashes_before','gate_events','all_requests','settings','arms')},ensure_ascii=True,indent=2))
  for arm in arms:print(json.dumps({k:v for k,v in arm.items() if k not in ('requests','gate_events','unique_decoded_ids')},ensure_ascii=True))
  assert gate.active==0 and proof['monitor_joined'],'owned work not drained'
  assert proof['production_tables_unchanged'],'production changed: diagnostic invalid'
if __name__=='__main__':main()
