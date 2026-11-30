"""Read-only replay of saved real search, including live mandatory Sheets dedup."""
import hashlib,http.client,json,threading
from pathlib import Path
import maps_reader as m
ROOT=Path(__file__).resolve().parent;S=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def get(path):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=8)
 try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
 finally:c.close()
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
jobs=get('/api/jobs');leads=get('/api/leads');old=next(j for j in jobs if j['id']=='234d688e1af245e68017c982b3182b46')
records=leads+[r for j in jobs for r in j['results']];known={v for r in records for v in m.p.identity(r)}|{'chain:'+str(r['chain_id']) for r in records if r.get('chain_id')}
pages={}
for f in (ROOT/'.runtime/evidence'/old['id']).glob('*.json'):
 d=json.loads(f.read_text(encoding='utf-8'))
 if d.get('http_status')==200 and d.get('curl_exit')==0:pages[d['url']]=f.with_suffix('.html')
calls=[]
def fetch(url):
 calls.append(url)
 if url not in pages:raise m.p.Unavailable('Real captured URL not available in this replay; no external source request')
 return pages[url].read_text(encoding='utf-8',errors='replace')
result=m.Reader(fetch=fetch,local_known=lambda:known).run(old['settings'],lambda _:None,threading.Event())
proof={'mode':'actual captured HTTP replay with live mandatory Sheets read; not a new live Maps search','unchanged_original_business_settings':True,'settings':old['settings'],'status':result['status'],'progress':result['progress'],'summary':result['summary'],'errors':result['errors'],'results':result['results'],'source_calls':len(calls)}
assert digest(get('/api/jobs'))==digest(jobs);assert digest(get('/api/leads'))==digest(leads)
proof['production_preserved']=True
(S/'parser263-strict-replay-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'status':result['status'],'reason':result['summary']['reason'],'results':[{'key':r['key'],'name':r['name'],'rating':r['rating'],'reviews':r['reviews'],'branches_min':r.get('branches_min')} for r in result['results']],'errors':result['errors'],'progress':result['progress'],'production_preserved':True},ensure_ascii=False))
