"""Replay only actual captured pages; no new network, no synthetic companies."""
import json,threading,sqlite3,time
from pathlib import Path
import maps_reader as m
from local_identity_index import LocalIdentityIndex
ROOT=Path(__file__).resolve().parent
source_job='7aa32471bada44cbbfd19291582c6c1d'
db=sqlite3.connect('file:'+(ROOT/'.runtime/workspace.sqlite3').as_posix()+'?mode=ro',uri=True)
job=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(source_job,)).fetchone()[0])
known=LocalIdentityIndex(db,m.p.identity).known('replay-no-persistent-job')
for (raw,) in db.execute('SELECT data FROM leads'):
 row=json.loads(raw);known.update(m.p.identity(row))
 if row.get('chain_id'):known.add('chain:'+str(row['chain_id']))
pages={}
for directory in (ROOT/'.runtime/evidence',ROOT/'scratch/rating-direct-live'):
 for meta in directory.rglob('*.json'):
  try:d=json.loads(meta.read_text(encoding='utf-8'));html=meta.with_suffix('.html')
  except (ValueError,OSError):continue
  if d.get('http_status')!=200 or d.get('curl_exit',0)!=0 or not html.exists() or not d.get('url'):continue
  url=d['url'];stamp=d.get('checked_at','')
  if url not in pages or stamp>pages[url][0]:pages[url]=(stamp,html)
calls=[];missing=[]
def fetch(url):
 calls.append(url)
 if url not in pages:
  missing.append(url);raise m.p.Unavailable('Captured page not available; network disabled')
 return pages[url][1].read_text(encoding='utf-8',errors='replace')
t=time.perf_counter();result=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:known).run(job['settings'],lambda _:None,threading.Event())
proof={'mode':'captured public pages only; original13niches/filters; not fresh live discovery','reference_job':source_job,'available_captured_urls':len(pages),'elapsed_wall':round(time.perf_counter()-t,4),'requested_urls':len(calls),'missing_captured_urls':len(missing),'status':result['status'],'progress':result['progress'],'summary':result['summary'],'errors':result['errors'],'results':result['results']}
(ROOT/'scratch/useful-coverage-replay.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in proof.items() if k not in ('summary','results')}|{'rejections':result['summary']['rejection_counts'],'results':[{'key':r['key'],'name':r['name'],'rating':r['rating'],'reviews':r['reviews'],'has_phone':bool(r['phones']),'has_whatsapp':bool(r['whatsapp'])} for r in result['results']]},ensure_ascii=False))
