"""Fresh, sequential discovery-only comparison. Writes evidence to scratch only.

No DB/jobs/history/outreach. Three previously observed URLs, not city coverage.
The baseline module must be the pre-edit backup. Each workload uses ONE HTTP.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import time
import maps_reader as current

ROOT=Path(__file__).resolve().parent
DEFAULT_BASELINE=ROOT/'backups/adaptive-pacing-1792972462489114200/maps_reader.py'
DEFAULT_SOURCE=ROOT/'scratch/live-speed-lookahead-1792972101543070700/proof.json'

def workload(source):
    proof=json.loads(source.read_text(encoding='utf-8'))
    urls=[r['url'] for r in proof['requests'][:3]]
    expected='https://yandex.ru/maps/213/moscow/search/'
    if len(urls)!=3 or len(set(urls))!=3 or not all(u.startswith(expected) for u in urls):
        raise ValueError('Expected exact three observed Maps search URLs')
    return urls

def measure(module,urls,out):
    http=module.SafeHTTP(evidence_dir=out/'evidence')
    seen=set(); pages=[]; started=time.perf_counter()
    for url in urls:
        t=time.perf_counter(); row={'url':url,'start_seconds':t-started}
        try:
            body=http.get(url)
            row['http_seconds']=time.perf_counter()-t
            parse_start=time.perf_counter()
            rows=module.parse_businesses(body,include_promoted=True,include_geography=True)
            ids={str(r['id']) for r in rows}
            row.update(status='ok',rows=len(rows),unique_page=len(ids),new_unique=len(ids-seen),org_ids=sorted(ids),decode_seconds=time.perf_counter()-parse_start)
            seen.update(ids)
        except Exception as exc:
            row.update(status=type(exc).__name__,error=str(exc))
        row.update(http_status=http.last_http_status,seconds=time.perf_counter()-t)
        pages.append(row)
        if row['status']!='ok': break  # Never retry failures or blocks.
    elapsed=time.perf_counter()-started
    result=dict(pages=pages,completed=len(pages)==3 and all(r['status']=='ok' for r in pages),fresh_unique=len(seen),org_ids=sorted(seen),seconds=elapsed,candidates_per_second=len(seen)/elapsed,reviewed_per_second=None,reviewed_rate_reason='Discovery only: qualification/contacts not executed; legacy reviewed metric unchanged',errors=[r for r in pages if r['status']!='ok'])
    out.mkdir(parents=True,exist_ok=True)
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,default=DEFAULT_BASELINE)
    parser.add_argument('--source-proof',type=Path,default=DEFAULT_SOURCE)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    allowed=[(ROOT/'scratch').resolve(),Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch').resolve()]
    output=args.output.resolve()
    if not any(output.is_relative_to(p) for p in allowed) or output.exists(): raise ValueError('Use a NEW directory under scratch')
    urls=workload(args.source_proof)
    spec=importlib.util.spec_from_file_location('old_maps_benchmark',args.baseline)
    baseline=importlib.util.module_from_spec(spec); spec.loader.exec_module(baseline)
    output.mkdir(parents=True)
    original=subprocess.run; original_sleep=time.sleep
    events=[]; budget_start=time.perf_counter(); requests=[0]
    def paced_sleep(seconds):
        t=time.perf_counter()
        original_sleep(seconds)
        events.append(dict(kind='local_pause',requested_seconds=seconds,start_seconds=t-budget_start,seconds=time.perf_counter()-t))
    def bounded_run(command,*a,**kw):
        remaining=145-(time.perf_counter()-budget_start)
        if remaining<=0: raise RuntimeError('Live comparison time budget reached')
        kw['timeout']=min(kw.get('timeout',remaining),remaining)
        kind='dns' if command[0]!='curl' else ('doh' if 'cloudflare-dns.com' in command[-1] else 'http')
        if kind in ('http','doh'):
            if requests[0]>=8: raise RuntimeError('Eight network requests comparison cap reached')
            requests[0]+=1
        t=time.perf_counter(); event=dict(kind=kind,start_seconds=t-budget_start)
        try:
            result=original(command,*a,**kw)
            event['returncode']=result.returncode
            return result
        except Exception as exc:
            event['error']=type(exc).__name__; raise
        finally:
            event['seconds']=time.perf_counter()-t; events.append(event)
    subprocess.run=bounded_run; time.sleep=paced_sleep
    try:
        old=measure(baseline,urls,output/'baseline')
        new=None
        if old['completed']:
            original_sleep(3.5)  # Conservative separation outside either workload.
            new=measure(current,urls,output/'adaptive')
    finally:
        subprocess.run=original; time.sleep=original_sleep
    summary=dict(scope='Fresh live three observed pages only; DNS/HTTP/decode/dedup included; no qualification, no contacts, no DB',baseline_file=str(args.baseline),baseline_sha256=hashlib.sha256(args.baseline.read_bytes()).hexdigest(),production_files={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ('maps_reader.py','maps_pacing.py')},urls=urls,baseline=old,adaptive=new,transport_events=events,http_requests=requests[0],comparison_seconds=time.perf_counter()-budget_start)
    if new:
        summary['same_unique_ids']=old['org_ids']==new['org_ids']
        summary['speedup']=new['candidates_per_second']/old['candidates_per_second']
        summary['target_10_reached']=new['completed'] and new['candidates_per_second']>=10
    (output/'comparison.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('baseline','adaptive','transport_events')},ensure_ascii=False,indent=2))
    for label,result in [('baseline',old),('adaptive',new)]:
        if result: print(label,json.dumps({k:v for k,v in result.items() if k not in ('pages','org_ids')},ensure_ascii=False))

if __name__=='__main__': main()
