"""GET-only production checks for the compact branch/maps/mail surface."""
import hashlib,http.client,json
from pathlib import Path
from playwright.sync_api import sync_playwright
S=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
BASE='http://127.0.0.1:8766'
def get(path):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=10)
 try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
 finally:c.close()
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
before=json.loads((S/'branch-mail-before.json').read_text(encoding='utf-8'));jobs=get('/api/jobs');reference=get('/api/jobs/f0d63bf05fb74a1e9284c12f61c0f4ff')
assert {j['id']:digest(j) for j in jobs}==before['jobs']
errors=[];unexpected=[]
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True)
 try:
  page=b.new_page(viewport={'width':1680,'height':1050});page.on('pageerror',lambda e:errors.append(str(e)))
  def guard(route):
   req=route.request
   if req.method!='GET' or not req.url.startswith(BASE+'/'):unexpected.append(req.method+' '+req.url);route.abort();return
   route.continue_()
  page.route('**/*',guard);page.goto(BASE,wait_until='networkidle');page.wait_for_function('() => document.getElementById("rows").children.length===2')
  assert page.locator('#rows .branch-count').all_text_contents()==['≥6','≥6']
  assert page.locator('#rows .rating-cell strong').all_text_contents()==['3,5','3,9']
  for i,row in enumerate(reference['results']):
   tr=page.locator('#rows tr').nth(i)
   assert tr.locator('a.maps-link').get_attribute('href')==row['maps_url']
   assert tr.locator('a.problem-link').get_attribute('href')==row['maps_url']
   assert row['address'] in tr.locator('a.problem-link').inner_text()
  assert len(page.locator('#table-container th').all_text_contents())==5
  page.screenshot(path=str(S/'branch-mail-production.png'),full_page=True)
  page.locator('#view-history').click();page.wait_for_function('() => document.getElementById("all-history-rows").children.length===15')
  assert page.locator('#console').is_visible()
  assert page.locator('#all-history-rows a.maps-link').count()==15
  for width in (1680,1440,1280,1024,768,390,320):
   page.set_viewport_size({'width':width,'height':1050});assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width
  assert not errors and not unexpected
 finally:b.close()
after=get('/api/jobs');leads=get('/api/leads');assert {j['id']:digest(j) for j in after}==before['jobs'];assert sorted(digest(r) for r in leads)==before['leads_hashes']
proof={'verified':True,'preserved_jobs':len(jobs),'preserved_leads':len(leads),'history_companies':15,'confirmed_minima':['≥6','≥6'],'problem_ratings':['3,5','3,9'],'five_compact_columns':True,'current_and_history_maps_verified':True,'no_production_POST':True,'browser_errors':errors,'unexpected_requests':unexpected,'mail_ui_tested_separately_with_TESTONLY_source':True}
(S/'branch-mail-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
