"""Isolated live Reader benchmark. No server/Store/write access to production DB.
Run: env -u PYTHONPATH <venv-python> benchmark_live_readonly.py --seconds 180 --requests 40
Only scratch/live-speed-* evidence/results written. Exact last settings + frozen known.
"""
import argparse,hashlib,json,pathlib,sqlite3,threading,time
import maps_reader as m
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parent
JID='6436e0ccbdce486e8fce1de9a5fd5a4d'
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=int,default=180);parser.add_argument('--requests',type=int,default=40);parser.add_argument('--label',default='bounded');args=parser.parse_args()
    if not 1<=args.requests<=100 or not 10<=args.seconds<=600:parser.error('bounded requests 1..100, seconds 10..600')
    destination=ROOT/'scratch'/('live-speed-'+args.label+'-'+str(time.time_ns()));destination.mkdir(parents=True)
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True)
    def fingerprint():
        tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {t:hashlib.sha256(json.dumps(sorted(db.execute('SELECT * FROM "'+t+'"').fetchall(),key=repr),ensure_ascii=False,default=repr).encode()).hexdigest() for t in tables}
    original=fingerprint();job=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(JID,)).fetchone()[0]);settings=job['settings']
    frozen=json.loads((ROOT/'scratch/measured-speed-known.json').read_text(encoding='utf-8'));known=set(frozen['keys'])
    event=threading.Event();http=m.SafeHTTP(evidence_dir=destination/'evidence');requests=[];snapshots=[];last={};diagnostics={};start=time.perf_counter();stop=None;parse_seconds=0;parse_calls=0
    def emit(v):
        last.clear();last.update(v)
        snapshots.append(dict(wall_seconds=time.perf_counter()-start,**v['progress']))
        # Historical candidates_per_second remains reviewed / whole-job wall.
        # This cold isolated Reader has no restored/cached discovery identities.
        if v['progress']['candidates']>diagnostics.get('fresh_unique_discovered',0):
            diagnostics.update(fresh_unique_discovered=v['progress']['candidates'],discovery_elapsed_seconds=time.perf_counter()-start)
        if v['results'] and 'first_eligible' not in diagnostics:
            diagnostics['first_eligible']=dict(requests=len(requests),seconds=time.perf_counter()-start,key=v['results'][0]['key'])
        if any(r.get('preparation_status')=='ready' for r in v['results']) and 'first_prepared' not in diagnostics:
            diagnostics['first_prepared']=dict(requests=len(requests),seconds=time.perf_counter()-start)

    def fetch(url):
        nonlocal stop
        if len(requests)>=args.requests or time.perf_counter()-start>=args.seconds:
            stop='benchmark_bound';event.set();raise m.p.Stopped(stop)
        row=dict(url=url,stage=last.get('progress',{}).get('stage'),start_seconds=time.perf_counter()-start)
        try:
            text=http.get(url);row['status']='ok';return text
        except m.p.Unavailable as exc:
            row.update(status=type(exc).__name__,error=str(exc));raise
        finally:
            row.update(seconds=time.perf_counter()-start-row['start_seconds'],http_status=http.last_http_status);requests.append(row);print(json.dumps(row,ensure_ascii=True),flush=True)
    actual_parse=m.parse_businesses
    def parse(*a,**kw):
        nonlocal parse_seconds,parse_calls
        t=time.perf_counter()
        try:return actual_parse(*a,**kw)
        finally:parse_seconds+=time.perf_counter()-t;parse_calls+=1
    timer=threading.Timer(args.seconds,event.set);timer.daemon=True;timer.start()
    try:
        with patch.object(m,'parse_businesses',parse):result=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:known.copy()).run(settings,emit,event)
    finally:timer.cancel()
    elapsed=time.perf_counter()-start;unchanged=fingerprint()==original
    diagnostics['fresh_unique_discovered_per_second']=diagnostics.get('fresh_unique_discovered',0)/diagnostics.get('discovery_elapsed_seconds',elapsed)
    proof=dict(discovery_diagnostics=diagnostics,scope='LIVE public sources, isolated Reader; production SQLite mode=ro; no production jobs',job_settings_from=JID,settings=settings,frozen_known_sha256=hashlib.sha256(json.dumps(sorted(known)).encode()).hexdigest(),known_count=len(known),bounds=vars(args),wall_seconds=elapsed,parse_seconds=parse_seconds,parse_calls=parse_calls,requests=requests,request_count=len(requests),request_seconds=sum(r['seconds'] for r in requests),source_discovery_per_second=result['progress']['candidates']/elapsed,reviewed_per_second=result['progress']['reviewed']/elapsed,accepted_per_second=len(result['results'])/elapsed,target_attained=len(result['results'])>=settings['limit'],benchmark_bound_reached=stop is not None or event.is_set(),production_tables_unchanged=unchanged,production_table_hashes=original,result=result,snapshots=snapshots)
    (destination/'proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    summary={k:v for k,v in proof.items() if k not in ('result','snapshots','production_table_hashes','requests','settings')};summary['progress']=result['progress'];summary['rejections']=result['summary']['rejection_counts'];summary['reason']=result['summary']['reason'];summary['proof']=str(destination/'proof.json');print(json.dumps(summary,ensure_ascii=True,indent=2),flush=True)
    assert unchanged,'Production DB changed during isolated benchmark';db.close()
if __name__=='__main__':main()
