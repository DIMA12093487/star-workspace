"""Production multi-niche UI and bounded real shared job acceptance."""
import json,time
from pathlib import Path
from playwright.sync_api import sync_playwright
from verify_unified_search_live import request,digest
BASE='http://127.0.0.1:8766';OUT=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
before=request('/api/jobs');leads=request('/api/leads');errors=[]
assert not any(j['status'] in ('running','stopping') for j in before)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True)
 try:
  page=b.new_page(viewport={'width':1440,'height':1100});page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto(BASE,wait_until='networkidle')
  page.locator('#niche-presets [data-query="кухни на заказ"]').click();page.locator('#niche-presets [data-query="окна и двери"]').click()
  assert page.locator('#selected-niches button').count()==2
  page.reload(wait_until='networkidle');assert page.locator('#selected-niches button').count()==2
  for w in (320,1440):
   page.set_viewport_size({'width':w,'height':1100});btn=page.locator('#catalog-toggle');assert btn.inner_text()=='Развернуть';a=btn.bounding_box();n=page.locator('#niche-presets').bounding_box();assert a['y']>=n['y']+n['height']-1;assert abs(a['x']+a['width']-n['x']-n['width'])<2
   btn.click();assert btn.inner_text()=='Свернуть';assert page.locator('#niche-presets [data-query]').count()==100;btn.click()
  page.screenshot(path=str(OUT/'multi-niche-production.png'),full_page=True);assert not errors
 finally:b.close()
settings=before[0]['settings']|{'query':'кухни на заказ','queries':['кухни на заказ','окна и двери'],'budget_seconds':45}
job=request('/api/jobs',{'kind':'maps','settings':settings});jid=job['id'];start=time.monotonic()
while job['status'] in ('running','stopping'):
 if time.monotonic()-start>90:request('/api/jobs/'+jid+'/cancel',{});raise AssertionError('bounded acceptance deadline')
 time.sleep(1);job=request('/api/jobs/'+jid)
after={j['id']:j for j in request('/api/jobs')}
assert all(digest(after[j['id']])==digest(j) for j in before);assert digest(request('/api/leads'))==digest(leads)
reports=job['summary'].get('discovery',[]);niches={r.get('query_niche') for r in reports};assert set(settings['queries'])<=niches,(niches,reports)
assert job['settings']['queries']==settings['queries'];assert job['summary']['dedup']['mode']=='local';assert len(job['results'])<=settings['limit']
assert len({r['key'] for r in job['results']})==len(job['results'])
saved=request('/api/jobs/'+jid);assert saved==job
proof={'verified':True,'job_id':jid,'queries':settings['queries'],'shared_limit':settings['limit'],'verification_budget_seconds':45,'status':job['status'],'progress':job['progress'],'both_niche_roots_requested':True,'results':[{'key':r['key'],'name':r['name']} for r in job['results']],'errors':job['errors'],'preserved_old_jobs':len(before),'preserved_leads':len(leads),'ui_selection_reload_and_expand_below_right':True,'browser_errors':errors}
(OUT/'multi-niche-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
