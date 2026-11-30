"""Bounded direct audit of the five disputed points; never writes saved jobs."""
import json,time,threading,sqlite3
from pathlib import Path
import maps_reader as m
from rating_verification import detail_metrics
root=Path(__file__).resolve().parent;a=json.loads((root/'scratch/rating-audit-latest.json').read_text(encoding='utf-8'))
folder=root/'scratch/rating-direct-live';folder.mkdir(exist_ok=True);http=m.SafeHTTP(evidence_dir=folder);pages={};findings=[];seeds=[]
for original in a['results']:
 oid=original['key'].split(':')[1];url=original['maps_url'];cached=next((f.with_suffix('.html') for f in folder.glob('*.json') if json.loads(f.read_text(encoding='utf-8')).get('url')==url),None)
 try:text=cached.read_text(encoding='utf-8') if cached and cached.exists() else http.get(url)
 except m.p.Blocked:raise
 except m.p.Unavailable as e:findings.append({'key':original['key'],'status':'unavailable'});continue
 pages[url]=text;metrics=detail_metrics(m.p.objects(text),oid)
 findings.append({'key':original['key'],'name':original['name'],'saved_rating':original['rating'],'saved_reviews':original['reviews'],'direct':metrics})
 source=original['evidence'][0]['url'];captured=next(p for p in a['pages'] if p['url']==source);raw=next(obj for obj in m.p.objects((root/Path(captured['file'])).read_text(encoding='utf-8')) if str(obj.get('id'))==oid and 'fullAddress' in obj and 'ratingData' in obj);seeds.append(raw)
calls=[]
def replay(url):
 calls.append(url)
 if '/search/' in url:return json.dumps(seeds,ensure_ascii=False)
 if url in pages:return pages[url]
 raise AssertionError('Website/contact request should not happen for disputed high-rated points: '+url)
settings=a['settings']|{'query':'проверка сохранённых точек','queries':['проверка сохранённых точек'],'discovery_passes':1,'until_target':False,'smart_search':False}
result=m.Reader(fetch=replay,sheets=lambda:set(),local_known=lambda:set()).run(settings,lambda _:None,threading.Event())
assert not result['results'];assert not result['errors'];assert result['summary']['rejection_counts']=={'rating_above_max':5}
proof={'verified':True,'mode':'actual saved zero SSR seeds + fresh exact-ID public Maps details; captured replay, not new city discovery','findings':findings,'replay_rejections':result['summary']['rejection_counts'],'website_calls':sum('yandex.ru' not in u for u in calls)}
(root/'scratch/rating-five-corrected-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
