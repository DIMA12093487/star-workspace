"""Bounded live positive-path probe of current defaults; production stays read-only."""
import argparse,hashlib,http.client,json,threading,time
from pathlib import Path
import maps_reader as m
S=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def get(path):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=8)
 try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
 finally:c.close()
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def main(query,budget):
 jobs=get('/api/jobs');leads=get('/api/leads');records=leads+[r for j in jobs for r in j['results']]
 known={k for r in records for k in m.p.identity(r)}|{'chain:'+str(r['chain_id']) for r in records if r.get('chain_id')}
 folder=S/('parser263-positive-'+time.strftime('%Y%m%d-%H%M%S'));folder.mkdir()
 settings=dict(query=query,city='Москва',limit=3,ranges_mode=True,rating_enabled=True,rating_min=0,rating_max=4.3,reviews_enabled=True,reviews_min=0,reviews_max_enabled=True,reviews_max=20,include_unrated=True,branches_enabled=False,site_enabled=False,phone_required=False,until_target=True,smart_search=True,budget_seconds=budget)
 r=m.Reader(evidence_dir=folder,local_known=lambda:known).run(settings,lambda _:None,threading.Event())
 assert len(r['results'])<=3
 for row in r['results']:
  assert row['rating'] is None or 0<=row['rating']<=4.3
  assert row['reviews'] is not None and 0<=row['reviews']<=20
  assert not m.p.is_known(row,known)
  assert not row.get('chain_id') or 'chain:'+str(row['chain_id']) not in known
 assert digest(get('/api/jobs'))==digest(jobs);assert digest(get('/api/leads'))==digest(leads)
 proof={'mode':'live actual default filters, read-only production; distinct from earlier network>=3 / maxreviews0 legacy search','settings':settings,'status':r['status'],'summary':r['summary'],'progress':r['progress'],'results':r['results'],'errors':r['errors'],'production_preserved':True,'evidence_dir':str(folder)}
 (folder/'proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');(S/'parser263-positive-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'status':r['status'],'reason':r['summary']['reason'],'progress':r['progress'],'rejection_counts':r['summary']['rejection_counts'],'results':[{'key':x['key'],'name':x['name'],'rating':x['rating'],'reviews':x['reviews'],'address':x['address'],'maps_url':x['maps_url']} for x in r['results']],'proof':str(folder/'proof.json'),'production_preserved':True},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--query',default='кухни на заказ');p.add_argument('--budget',type=int,default=90);a=p.parse_args();assert 10<=a.budget<=600;main(a.query,a.budget)
