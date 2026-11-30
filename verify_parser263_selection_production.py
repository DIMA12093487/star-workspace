"""Production browser: real selected-only files and all-run history, no Google write."""
import csv,hashlib,http.client,io,json
from pathlib import Path
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook
BASE='http://127.0.0.1:8766';S=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def get(path):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=8)
 try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
 finally:c.close()
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
jobs=get('/api/jobs');leads=get('/api/leads');refs=[];chosen={}
for job in jobs:
 for row in job.get('results',[]):
  if row.get('key') in chosen or row.get('excluded'):continue
  refs.append({'job_id':job['id'],'key':row['key']});chosen[row['key']]=row
  if len(refs)==2:break
 if len(refs)==2:break
assert len(refs)==2
errors=[];posts=[];unexpected=[]
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True)
 try:
  page=b.new_page(viewport={'width':1440,'height':1100},accept_downloads=True);page.on('pageerror',lambda e:errors.append(str(e)))
  def guard(route):
   req=route.request
   if not req.url.startswith(BASE+'/'):unexpected.append(req.url);route.abort();return
   if req.method=='POST':
    payload=req.post_data_json
    if req.url!=BASE+'/api/exports/selected' or payload.get('format') not in ('xlsx','csv','json'):unexpected.append(req.url);route.abort();return
    posts.append(payload)
   elif req.method!='GET':unexpected.append(req.method);route.abort();return
   route.continue_()
  page.route('**/*',guard);page.goto(BASE,wait_until='networkidle')
  assert page.title()=='Star Parser 26.3';assert page.locator('h1').inner_text()=='Star Parser 26.3'
  for gone in ('history','until-target','smart-search','more-settings','hide-networks'):assert page.locator('#'+gone).count()==0,gone
  assert page.evaluate('window.SimpleParser.nicheCatalog.length')==100
  assert page.locator('#niche-presets [data-query]').count()==8
  page.locator('#catalog-toggle').click();assert page.locator('#niche-presets [data-query]').count()==100;page.locator('#catalog-toggle').click()
  page.locator('#view-history').click();assert page.locator('.history-job').count()==len(jobs);assert int(page.locator('#history-row-count').inner_text())==len(jobs)
  assert page.locator('#history-export-format').is_visible();assert set(page.locator('#history-export-format option').evaluate_all('ns=>ns.map(n=>n.value)'))=={'xlsx','json','csv','google'}
  assert page.locator('#history-export-download').is_disabled()
  for ref in refs:page.locator(f'.history-job[data-job-id="{ref["job_id"]}"] input[data-key="{ref["key"]}"]').check()
  assert page.locator('.history-companies input:checked').count()==2
  for fmt in ('xlsx','json','csv'):
   page.locator('#history-export-format').select_option(fmt)
   with page.expect_download() as downloaded:page.locator('#history-export-download').click()
   path=S/('parser263-selected.'+fmt);downloaded.value.save_as(path)
   page.wait_for_function('() => !document.getElementById("history-export-download").disabled')
   if fmt=='json':assert {r['key'] for r in json.loads(path.read_text(encoding='utf-8'))['results']}==set(chosen)
   elif fmt=='csv':
    rows=list(csv.reader(io.StringIO(path.read_text(encoding='utf-8-sig')),delimiter=';'));assert len(rows)==3;assert {r[0] for r in rows[1:]}=={r['name'] for r in chosen.values()}
   else:
    ws=load_workbook(path,data_only=False).active;assert ws.max_row==3 and ws.max_column==14;assert {ws.cell(r,1).value for r in (2,3)}=={r['name'] for r in chosen.values()}
  assert len(posts)==3 and all(x['selection']==refs for x in posts)
  for label in ('Кандидаты','Отфильтровано','Компаний/с','Время'):assert label in page.locator('.counters').inner_text()
  frozen=page.locator('#count-elapsed').inner_text();page.wait_for_timeout(1200);assert page.locator('#count-elapsed').inner_text()==frozen
  for width in (320,390,768,1024,1440,1680):
   page.set_viewport_size({'width':width,'height':1100});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
  page.set_viewport_size({'width':1440,'height':1100});page.screenshot(path=str(S/'parser263-selection-production.png'),full_page=True)
  assert not errors and not unexpected
 finally:b.close()
assert digest(get('/api/jobs'))==digest(jobs);assert digest(get('/api/leads'))==digest(leads)
proof={'verified':True,'preserved_jobs':len(jobs),'preserved_leads':len(leads),'selected_refs':refs,'exact_selected_keys':list(chosen),'files':['xlsx','json','csv'],'google_format_visible':True,'google_live_not_attempted':'existing OAuth refresh rejected invalid_grant; no authorization change approved','stats_labels':True,'terminal_clock_frozen':True,'all_jobs_visible':len(jobs),'browser_errors':errors,'unexpected_requests':unexpected,'only_allowed_POSTs':len(posts)}
(S/'parser263-selection-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
