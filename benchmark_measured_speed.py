"""Read-only captured real-job replay; no Store, live HTTP or fabricated bodies.
Run from project root. Outputs only scratch/measured-speed-* artifacts.
"""
import hashlib, importlib.util, json, pathlib, socket, sqlite3, statistics, subprocess, threading, time
from unittest.mock import patch
import maps_reader as after
from local_identity_index import identities
ROOT=pathlib.Path(__file__).resolve().parent
JID='6436e0ccbdce486e8fce1de9a5fd5a4d'
BACKUP=ROOT/'backups/measured-speed-1792970616361843700/maps_reader.py'
spec=importlib.util.spec_from_file_location('measured_before',BACKUP)
before=importlib.util.module_from_spec(spec); spec.loader.exec_module(before)
db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True)
def fingerprint():
    tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {t:hashlib.sha256(json.dumps(sorted(db.execute('SELECT * FROM "'+t+'"').fetchall(),key=repr),ensure_ascii=False,default=repr).encode()).hexdigest() for t in tables}
original=fingerprint()
job=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(JID,)).fetchone()[0])
checkpoint=json.loads(db.execute('SELECT data FROM reader_checkpoints WHERE job_id=?',(JID,)).fetchone()[0])
known=set(); prior_jobs=0
for raw, in db.execute('SELECT data FROM jobs'):
    old=json.loads(raw)
    if old['id']==JID or old.get('created_at','')>=job['created_at']:continue
    prior_jobs+=1
    for r in old.get('results',[]):known.update(identities(r,after.p.identity))
leads=[]
for raw, in db.execute('SELECT data FROM leads'):
    r=json.loads(raw);leads.append(r);known.update(identities(r,after.p.identity))
(ROOT/'scratch/measured-speed-known.json').write_text(json.dumps(dict(keys=sorted(known),prior_jobs=prior_jobs,current_leads=len(leads),limitation='Prior job results plus current leads; baseline exact rejection IDs/counters gate historical comparability.'),ensure_ascii=False,indent=2),encoding='utf-8')
metadata={}
for file in (ROOT/'.runtime/evidence'/JID).glob('*.json'):
    meta=json.loads(file.read_text(encoding='utf-8'));metadata[meta['url']]=(meta,file.with_suffix('.html').read_text(encoding='utf-8',errors='replace'))
class CoverageStop(BaseException):pass
def forbidden(*args,**kwargs):raise AssertionError('Network/process forbidden in captured replay')
def run(module,cancel_prefix):
    event=threading.Event();calls=[];last={};missing=[];parse_seconds=0;parse_calls=0
    real_parse=module.parse_businesses
    def parse(*args,**kwargs):
        nonlocal parse_seconds,parse_calls
        start=time.perf_counter()
        try:return real_parse(*args,**kwargs)
        finally:parse_seconds+=time.perf_counter()-start;parse_calls+=1
    def fetch(url):
        if url not in metadata:missing.append(url);raise CoverageStop(url)
        meta,text=metadata[url];calls.append(url)
        if cancel_prefix and len(calls)==job['progress']['fetched']:event.set()
        if meta.get('http_status')!=200 or meta.get('curl_exit')!=0:
            raise module.p.Unavailable('Recorded transport failure, not an empty response')
        return text
    def emit(value):last.clear();last.update(value)
    start=time.perf_counter()
    with patch.object(module,'parse_businesses',parse):
        try:out=module.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:known.copy()).run(job['settings'],emit,event);stopped=False
        except CoverageStop:out=last.copy();stopped=True
    elapsed=time.perf_counter()-start
    return dict(cpu_wall_seconds=elapsed,parse_seconds=parse_seconds,parse_calls=parse_calls,covered_requests=len(calls),calls=calls,uncaptured_urls=missing,coverage_stop=stopped,accepted_keys=[r['key'] for r in out['results']],reviewed=out['progress']['reviewed'],rejections=out['summary']['rejection_counts'],rejected_keys=[r['key'] for r in out.get('summary',{}).get('rejected_samples',[])],checkpoint=out.get('checkpoint'))
proof=dict(job_id=JID,settings=job['settings'],known_count=len(known),evidence_pages=len(metadata),historical_live_seconds=job['progress']['elapsed_seconds'],scope='Captured request prefix only. CPU wall excludes network, DNS and required pacing. No full target or live speedup claim.',runs={})
with patch.object(socket,'socket',forbidden),patch.object(socket,'getaddrinfo',forbidden),patch.object(subprocess,'run',forbidden):
    for label,module in [('before',before),('after',after)]:
        trials=[run(module,True) for _ in range(5)]
        first=trials[0]
        assert first['rejections']==job['summary']['rejection_counts']
        assert first['rejected_keys']==[r['key'] for r in job['summary']['rejected_samples']]
        assert first['accepted_keys']==[r['key'] for r in job['results']]
        assert first['reviewed']==job['progress']['reviewed']
        proof['runs'][label]=dict(prefix=first,cpu_wall_seconds=[r['cpu_wall_seconds'] for r in trials],cpu_wall_median=statistics.median(r['cpu_wall_seconds'] for r in trials),parse_median=statistics.median(r['parse_seconds'] for r in trials),coverage=run(module,False))
    # Actual saved checkpoint continuation, never a production worker.
    event=threading.Event();continuation_calls=[];unknown=[]
    def continuation_fetch(url):
        if url not in metadata:unknown.append(url);raise CoverageStop(url)
        continuation_calls.append(url);return metadata[url][1]
    values=[]
    try:
        after.Reader(fetch=continuation_fetch,sheets=lambda:set(),local_known=lambda:known.copy()).run(job['settings'],values.append,event,resume=checkpoint)
    except CoverageStop:pass
    proof['actual_checkpoint_continuation']=dict(covered_requests=len(continuation_calls),unknown=unknown,accepted=len(values[-1]['results']),root_refetched=job['summary']['discovery'][0]['url'] in continuation_calls)
assert fingerprint()==original,'Production database changed'
proof['production_tables_unchanged']=True;proof['production_table_hashes']=original
proof['network_calls']=0;proof['pacing_source_unchanged']='SafeHTTP.get unchanged'
proof['cpu_median_seconds_saved']=proof['runs']['before']['cpu_wall_median']-proof['runs']['after']['cpu_wall_median']
proof['request_savings_on_actual_capture']=proof['runs']['before']['prefix']['covered_requests']-proof['runs']['after']['prefix']['covered_requests']
path=ROOT/'scratch/measured-speed-acceptance.json';path.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
for label,data in proof['runs'].items():print(label,json.dumps({k:v for k,v in data.items() if k not in ('prefix','coverage')},ensure_ascii=True), 'requests',data['prefix']['covered_requests'],'parses',data['prefix']['parse_calls'],'coverage_stop',data['coverage']['uncaptured_urls'])
print('database_unchanged',True,'cpu_seconds_saved',proof['cpu_median_seconds_saved'],'actual_request_savings',proof['request_savings_on_actual_capture'],'proof',path)
db.close()
