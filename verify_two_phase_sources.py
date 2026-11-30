"""Read back each accepted point against this live job's saved public source."""
import hashlib,json,math
from pathlib import Path
from urllib.request import urlopen
import maps_reader as m
ROOT=Path(__file__).resolve().parent
job_id=json.loads((ROOT/'scratch/two-phase-live-job-id.json').read_text())['job_id']
with urlopen('http://127.0.0.1:8766/api/jobs/'+job_id,timeout=10) as response:job=json.load(response)
checks=[]
for row in job['results']:
    oid=row['key'].removeprefix('org:');source=row['evidence'][0]['url'];key=hashlib.sha256(source.encode()).hexdigest()[:20]
    directory=ROOT/'.runtime/evidence'/job_id
    meta=json.loads((directory/(key+'.json')).read_text(encoding='utf-8'))
    assert meta['http_status']==200 and meta['curl_exit']==0 and meta['url']==source
    html=(directory/(key+'.html')).read_text(encoding='utf-8')
    matches=[r for r in m.parse_businesses(html,include_promoted=True) if r['id']==oid and r['address']==row['address']]
    assert matches,(oid,row['address'])
    exact=next((r for r in matches if r['rating']==row['rating'] and r['reviews']==row['reviews']),None)
    if exact is None:
        assert row.get('rating_verification')=='verified'
        detail=next(e for e in row['evidence'] if e.get('kind')=='public_maps_detail_metrics' and e.get('org_id')==oid and e.get('status')=='verified')
        detailkey=hashlib.sha256(detail['url'].encode()).hexdigest()[:20]
        metrics=m.detail_metrics(m.p.objects((directory/(detailkey+'.html')).read_text(encoding='utf-8')),oid)
        assert metrics['status']=='verified' and metrics['rating']==row['rating'] and metrics['reviews']==row['reviews']
    assert m.p.in_city(row['address'],job['settings']['city'])
    assert any(r['status'] in ('open','operating') for r in matches)
    assert row['rating'] is not None and 0<row['rating']<=job['settings']['rating_max']
    checks.append({'key':row['key'],'name':row['name'],'address':row['address'],'rating':row['rating'],'reviews':row['reviews'],'maps_url':row['maps_url'],'source_url':source,'http_status':200,'checked_at':meta['checked_at'],'exact_id_address_metrics':True})
proof={'verified':True,'job_id':job_id,'observed_status':job['status'],'count':len(checks),'points':checks}
(ROOT/'scratch/two-phase-exact-source-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(proof,ensure_ascii=False))
