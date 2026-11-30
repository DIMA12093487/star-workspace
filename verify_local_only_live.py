"""One bounded real production retry of latest failed search; filters unchanged."""
import time,json
from pathlib import Path
from verify_unified_search_live import request,digest
before=request('/api/jobs');leads=request('/api/leads')
assert not any(j['status'] in ('running','stopping') for j in before)
reference=before[0];settings=reference['settings']|{'budget_seconds':60}
job=request('/api/jobs',{'kind':'maps','settings':settings});jid=job['id'];start=time.monotonic()
while job['status'] in ('running','stopping'):
 if time.monotonic()-start>105:
  request('/api/jobs/'+jid+'/cancel',{});raise AssertionError('bounded verification timeout')
 time.sleep(1);job=request('/api/jobs/'+jid)
after={j['id']:j for j in request('/api/jobs')}
assert all(digest(after[j['id']])==digest(j) for j in before)
assert digest(request('/api/leads'))==digest(leads)
assert job['summary']['dedup']=={'mode':'local','google_checked':False}
assert job['progress']['fetched']>0,job['errors']
assert not any('Sheets' in str(e) for e in job['errors'])
proof={'verified':True,'mode':'actual latest search retry; same business filters, verification budget60sec instead of600','reference':reference['id'],'job_id':jid,'settings':settings,'status':job['status'],'progress':job['progress'],'summary':job['summary'],'results':[{'key':r['key'],'name':r['name']} for r in job['results']],'errors':job['errors'],'preserved_jobs':len(before),'preserved_leads':len(leads)}
Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/local-only-live-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(proof,ensure_ascii=False))
