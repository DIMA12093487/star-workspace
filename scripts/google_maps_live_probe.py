"""Explicit read-only live proof; no panel server, login, POST or user profile."""
import json
import sys
import threading
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import google_maps_reader as g

root=Path(__file__).resolve().parents[1]/'fixtures'/'google_maps'
root.mkdir(parents=True,exist_ok=True)
proof=[]
transport=g.PublicBrowserTransport()
try:
    for lang,query in [('ru','мебель Шатура'),('ru','мебель в городе Шатура Россия'),('en','furniture in Shatura Russia')]:
        url='https://www.google.com/maps/search/'+quote(query,safe='')+'/?hl='+lang+('&gl=us' if lang=='en' else '')
        text=transport.get(url)
        seeds=g.parse_search(text)
        proof.append(dict(url=url,checked_at=g.m.p.stamp(),limited=('ограниченная версия' in text.lower() or 'limited version' in text.lower()),observed=len(seeds),places=seeds))
finally:transport.close()
(root/'public-version-probe.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
print('Public variants:',[(p['limited'],p['observed']) for p in proof])
# An actual stop then continuation, with the same normalized settings/private state.
settings=dict(city='Шатура',queries=['мебель'],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False)
stop=threading.Event();updates=[]
def emit(event):
    updates.append(event)
    if len(event.get('results',[]))==1:stop.set()
r=g.Reader(evidence_dir=root/'live-resume-evidence')
first=r.run(settings,emit,stop)
assert first['status']=='cancelled' and len(first['results'])==1, first
stop.clear()
second=r.run(settings,lambda e:None,stop,resume=first['checkpoint'])
assert second['status']=='completed' and len(second['results'])==2,second
assert second['results'][0]['key']==first['results'][0]['key']
(root/'live-resume.json').write_text(json.dumps(dict(first=first,second=second),ensure_ascii=False,indent=2),encoding='utf8')
print('Live resume:',first['status'],len(first['results']),'->',second['status'],len(second['results']))
# Keep small exact DOM excerpts from the real public pages for deterministic tests.
for n,row in enumerate(second['results']):
    key=g.hashlib.sha256(row['maps_url'].encode()).hexdigest()[:20]
    page=root/'live-resume-evidence'/(key+'.html')
    soup=g.BeautifulSoup(page.read_text(encoding='utf8'),'html.parser')
    small='<html>'+''.join(str(e) for e in soup.select('h1,[data-item-id],[role=img],button[jsaction$=".category"]'))+'</html>'
    (root/f'live-detail-{n+1}.html').write_text(small,encoding='utf8')
print(json.dumps([{k:r[k] for k in ('key','name','address','rating','reviews','phones')} for r in second['results']],ensure_ascii=False))
