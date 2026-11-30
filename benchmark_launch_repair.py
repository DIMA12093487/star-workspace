"""Offline before/after CPU benchmark on immutable captured source pages."""
import ast
import gc
import hashlib
import json
import statistics
import time
from pathlib import Path
import maps_reader as m
ROOT=Path(__file__).resolve().parent
old_ast=ast.parse((ROOT/'backups/launch-repair-20261024/maps_reader.py').read_text(encoding='utf-8'))
fn=next(n for n in old_ast.body if isinstance(n,ast.FunctionDef) and n.name=='parse_businesses')
namespace=dict(m.__dict__)
exec(compile(ast.Module(body=[fn],type_ignores=[]),'<baseline-parse-businesses>','exec'),namespace)
before=namespace['parse_businesses']
paths=sorted((ROOT/'.runtime/evidence/e7576faab64241c49dff0e7c5939e171').glob('*.html'),key=lambda p:p.stat().st_size,reverse=True)
pages=[]
for path in paths:
    text=path.read_text(encoding='utf-8',errors='replace')
    try:rows=before(text,include_promoted=True,include_geography=True)
    except m.p.Unavailable:continue
    if rows:pages.append((path,text,rows))
    if len(pages)==3:break
assert pages,'need actual captured business pages'
report={'metric':'parse_businesses wall CPU-stage seconds per captured page, both flags enabled','samples_per_page':5,'network_requests':0,'pages':[]}
for path,text,expected in pages:
    baseline=[];current=[]
    for i in range(5):
        for label,func,target in [('before',before,baseline),('after',m.parse_businesses,current)] if i%2==0 else [('after',m.parse_businesses,current),('before',before,baseline)]:
            gc.collect();start=time.perf_counter();actual=func(text,include_promoted=True,include_geography=True);target.append(time.perf_counter()-start)
            assert actual==expected,(path,label,'different full rows')
    b=statistics.median(baseline);a=statistics.median(current)
    report['pages'].append({'file':str(path.relative_to(ROOT)),'utf8_bytes':len(text.encode()),'rows':len(expected),'before_seconds':baseline,'after_seconds':current,'before_median':b,'after_median':a,'speedup':b/a,'identical_rows':True,'result_sha256':hashlib.sha256(json.dumps(expected,sort_keys=True,ensure_ascii=False).encode()).hexdigest()})
report['aggregate_before_median_sum']=sum(p['before_median'] for p in report['pages'])
report['aggregate_after_median_sum']=sum(p['after_median'] for p in report['pages'])
report['aggregate_speedup']=report['aggregate_before_median_sum']/report['aggregate_after_median_sum']
(ROOT/'scratch/launch-repair-benchmark.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,indent=2))
