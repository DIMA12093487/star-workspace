"""Verify real saved weak-branch metrics against captures and production DOM."""
import hashlib,json,sqlite3
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
import maps_reader as maps
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'; JOB='e7576faab64241c49dff0e7c5939e171'
with urlopen(BASE+'/api/jobs/'+JOB,timeout=5) as r:job=json.load(r)
row=next(r for r in job['results'] if r['name']=='Диана')
points=sorted([b for b in row['branch_evidence'] if 0<(b.get('rating') or 0)<=job['settings']['rating_max']+1e-6],key=lambda b:(b['rating'],-b['reviews'],b['org_id']))
assert len(points)==34
sources={}
for point in points:
    url=point['source_url']
    if url not in sources:
        text=(ROOT/'.runtime/evidence'/JOB/(hashlib.sha256(url.encode()).hexdigest()[:20]+'.html')).read_text(encoding='utf-8')
        sources[url]={r['id']:r for r in maps.parse_businesses(text,include_promoted=True)}
    actual=sources[url][point['org_id']]
    assert str(actual['chain']['id'])==str(row['chain_id'])
    assert actual['address']==point['address']
    assert abs(actual['rating']-point['rating'])<1e-6 and actual['reviews']==point['reviews']
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
        page=browser.new_page(viewport={'width':1440,'height':1050})
        page.add_init_script("localStorage.setItem('repustar.simple.provider','yandex')")
        page.route('**/*',lambda route:route.continue_() if route.request.method=='GET' and route.request.url.startswith(BASE+'/') else route.abort())
        page.goto(BASE);page.wait_for_function('document.querySelectorAll("#rows tr").length===10')
        line=page.locator('#rows tr').filter(has=page.locator('.company-name',has_text='Диана'))
        expected=[format(p['rating'],'.1f').rstrip('0').rstrip('.').replace('.',',') for p in points[:3]]
        assert line.locator('.rating-cell strong').all_text_contents()==expected
        assert line.locator('.problem-more').inner_text()=='Ещё 31'
        assert line.locator('.branch-count').inner_text()=='Найдено 85'
        line.locator('.problem-more').click()
        assert page.locator('#details-body .problem-list li').count()==34
        actual_ids={urlsplit(u).path.strip('/').split('/')[-1] for u in page.locator('#details-body .problem-list a').evaluate_all('(items)=>items.map(a=>a.href)')}
        assert actual_ids=={p['org_id'] for p in points}
        assert 'Источники' not in page.locator('#details-body').inner_text()
        page.screenshot(path=str(ROOT/'scratch/diana-problems-production.png'),full_page=True)
    finally:browser.close()
proof={'verified':True,'company':'Диана','observed_branches':len(row['branch_evidence']),'exact_count_proven':False,'all_weak_branches_verified':len(points),'captured_sources':len(sources),'visible_without_click':3,'more_count':31,'lowest':[{'org_id':p['org_id'],'rating':round(p['rating'],1),'reviews':p['reviews'],'address':p['address']} for p in points[:3]],'source_timestamps_preserved':True,'fresh_source_lookup':False}
(ROOT/'scratch/diana-problems-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(proof,ensure_ascii=False))
