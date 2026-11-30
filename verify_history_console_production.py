"""GET-only acceptance for aggregate history on the actual running app."""
import hashlib,http.client,json
from pathlib import Path
from playwright.sync_api import sync_playwright
SCRATCH=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
BASE='http://127.0.0.1:8766'
def request(path):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=10)
 try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
 finally:c.close()
def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
before=json.loads((SCRATCH/'history-console-before.json').read_text(encoding='utf-8'))
jobs=request('/api/jobs');expected={}
for job in jobs:
 for row in job.get('results',[]):
  if row.get('excluded') is not True:expected.setdefault(row['key'],row['name'])
errors=[];unexpected=[]
with sync_playwright() as p:
 browser=p.chromium.launch(channel='chrome',headless=True)
 try:
  page=browser.new_page(viewport={'width':1680,'height':1080});page.on('pageerror',lambda e:errors.append(str(e)))
  def guard(route):
   req=route.request
   if req.method!='GET' or not req.url.startswith(BASE+'/'):unexpected.append(req.method+' '+req.url);route.abort();return
   route.continue_()
  page.route('**/*',guard);page.goto(BASE,wait_until='networkidle');page.locator('#view-history').click()
  page.wait_for_function('(n) => document.getElementById("all-history-rows").children.length===n',arg=len(expected))
  names=page.locator('#all-history-rows .company-name').all_text_contents();assert sorted(names)==sorted(expected.values())
  assert int(page.locator('#history-row-count').inner_text())==len(expected)
  assert page.locator('#console').is_visible() and page.locator('#view-log').count()==0
  table=page.locator('.companies-panel').bounding_box();console=page.locator('#console').bounding_box();assert console['x']>=table['x']+table['width']-1
  assert '118' in page.locator('#log-content').inner_text()
  page.screenshot(path=str(SCRATCH/'history-console-production.png'),full_page=True)
  page.locator('#view-companies').click();assert page.locator('#console').is_visible()
  page.locator('#view-history').click()
  for width in (1680,1440,1280,1024,768,390,320):
   page.set_viewport_size({'width':width,'height':1080});assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width
  page.set_viewport_size({'width':390,'height':1080})
  table=page.locator('.companies-panel').bounding_box();console=page.locator('#console').bounding_box();assert console['y']>=table['y']+table['height']-1
  assert not errors and not unexpected
 finally:browser.close()
after=request('/api/jobs');assert {j['id']:digest(j) for j in after}==before['job_hashes'];assert digest(request('/api/leads'))==before['leads_digest']
proof={'verified':True,'history_unique_companies':len(expected),'preserved_jobs':len(jobs),'browser_errors':errors,'unexpected_requests':unexpected,'desktop_console_right':True,'mobile_console_below':True,'no_production_POST':True,'widths':[1680,1440,1280,1024,768,390,320]}
(SCRATCH/'history-console-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
