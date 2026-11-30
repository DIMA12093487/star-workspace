"""Bounded actual production search with unchanged saved business criteria.

Adds one explicit real search job, reads Google only through the normal parser;
never imports, exports to Google, checks registration, or sends messages.
"""
import argparse,hashlib,http.client,json,time
from pathlib import Path
import maps_reader as m
BASE='http://127.0.0.1:8766';SCRATCH=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def request(path,body=None):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=15)
 try:
  headers={} if body is None else {'Content-Type':'application/json','Origin':BASE,'X-Repustar-Request':'1'}
  c.request('GET' if body is None else 'POST',path,body=None if body is None else json.dumps(body,ensure_ascii=False).encode(),headers=headers)
  r=c.getresponse();raw=r.read();assert r.status in (200,201),(r.status,raw[:200]);return json.loads(raw)
 finally:c.close()
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def verify(budget=180):
 before=request('/api/jobs');leads=request('/api/leads')
 assert not any(j['status'] in ('running','stopping') for j in before),'do not disturb active user search'
 reference=next(j for j in before if j['id']=='3c23d8159ee84ec89e9d8a15f27e7995')
 settings=reference['settings']|{'until_target':True,'limit':10,'budget_seconds':budget}
 # Only coverage/goal controls may change; all business filters stay untouched.
 for k,v in reference['settings'].items():
  if k not in ('until_target','limit','budget_seconds'):assert settings[k]==v
 known={v for record in leads+[r for j in before for r in j['results']] for v in m.p.identity(record)}
 chains={str(r['chain_id']) for j in before for r in j['results'] if r.get('chain_id')}
 job=request('/api/jobs',{'kind':'maps','settings':settings});jid=job['id'];started=time.monotonic();updates=[];last=None
 assert job['settings']['until_target'] is True
 while job['status'] in ('running','stopping'):
  if time.monotonic()-started>budget+60:
   request('/api/jobs/'+jid+'/cancel',{});raise AssertionError('job exceeded its explicit budget plus HTTP boundary')
  time.sleep(1);job=request('/api/jobs/'+jid)
  current=[job['status'],job.get('progress')]
  if current!=last:
   updates.append({'observed_after_seconds':round(time.monotonic()-started,3),'status':job['status'],'progress':job.get('progress')});last=current
   if len(updates)%20==1:print(json.dumps(updates[-1],ensure_ascii=False),flush=True)
 saved=request('/api/jobs/'+jid);after=request('/api/jobs');after_by_id={j['id']:j for j in after}
 assert saved==after_by_id[jid]
 assert {j['id'] for j in after}=={j['id'] for j in before}|{jid}
 assert all(digest(after_by_id[j['id']])==digest(j) for j in before)
 assert digest(request('/api/leads'))==digest(leads)
 assert saved['status']!='completed' or len(saved['results'])==10,'shortfall must never be called completed'
 assert len(saved['results'])<=10
 for r in saved['results']:
  assert not m.p.is_known(r,known),(r['name'],'previously accepted')
  assert not r.get('chain_id') or str(r['chain_id']) not in chains,(r['name'],'known chain')
 proof={'verified':True,'job_id':jid,'mode':'actual live production search with saved business criteria; coverage/target controls only','settings':saved['settings'],'status':saved['status'],'progress':saved['progress'],'summary':saved['summary'],'errors':saved['errors'],'results':[{'key':r['key'],'name':r['name'],'chain_id':r.get('chain_id')} for r in saved['results']],'observed_updates':updates,'preserved_old_jobs':len(before),'preserved_leads':len(leads),'no_import_or_messages_or_google_writes':True}
 path=SCRATCH/'unified-parser-live-proof.json';path.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({k:v for k,v in proof.items() if k not in ('observed_updates','settings')},ensure_ascii=False))
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--budget',type=int,default=180);args=parser.parse_args();assert 10<=args.budget<=600;verify(args.budget)
