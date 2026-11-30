"""Verify flat point history and real selected files on production, no Google calls."""
import csv,io,json,re
from pathlib import Path
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook
from verify_unified_search_live import request,digest
BASE='http://127.0.0.1:8766';OUT=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
jobs=request('/api/jobs');leads=request('/api/leads');expected={};raw=0
for j in sorted(jobs,key=lambda j:(j.get('created_at',''),j['id']),reverse=True):
 if j.get('kind','maps')!='maps':continue
 for r in j.get('results',[]):
  if not r.get('key') or r.get('excluded') is True:continue
  raw+=1
  org=str(r.get('org_id') or '')
  if not org:
   match=re.search(r'/org/(?:[^/]+/)?(\d+)(?:/|$|[?#])',r.get('maps_url') or '')
   if match:org=match[1]
  if not org and re.fullmatch(r'org:\d+',r['key']):org=r['key'][4:]
  identity='org:'+org if org else r['key']
  expected.setdefault(identity,{'job_id':j['id'],'key':r['key'],'row':r})
errors=[];posts=[];unexpected=[]
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True)
 try:
  page=b.new_page(viewport={'width':1440,'height':1100},accept_downloads=True);page.on('pageerror',lambda e:errors.append(str(e)))
  def guard(route):
   r=route.request
   if not r.url.startswith(BASE+'/'):unexpected.append(r.url);route.abort();return
   if r.method=='POST':
    if r.url!=BASE+'/api/exports/selected' or r.post_data_json.get('format') not in ('json','csv','xlsx'):unexpected.append(r.url);route.abort();return
    posts.append(r.post_data_json)
   elif r.method!='GET':unexpected.append(r.method);route.abort();return
   route.continue_()
  page.route('**/*',guard);page.goto(BASE,wait_until='networkidle');page.locator('#view-history').click()
  assert page.locator('.history-job').count()==0
  assert page.locator('#all-history-rows tr').count()==len(expected)
  assert page.locator('#history-row-count').inner_text()==str(len(expected))
  checks=page.locator('#all-history-rows input[type=checkbox]')
  actual=checks.evaluate_all('ns=>ns.map(n=>({job_id:n.dataset.jobId,key:n.dataset.key}))')
  assert {(r['job_id'],r['key']) for r in actual}=={(r['job_id'],r['key']) for r in expected.values()}
  assert page.locator('#history-export-download').is_disabled()
  chosen=actual[:2];assert len(chosen)==2
  for i in range(2):checks.nth(i).check()
  for tab in ('console','companies','history'):page.locator('#view-'+tab).click()
  assert page.locator('#all-history-rows input:checked').count()==2
  for fmt in ('json','csv','xlsx'):
   page.locator('#history-export-format').select_option(fmt)
   with page.expect_download() as d:page.locator('#history-export-download').click()
   path=OUT/('flat-history-production.'+fmt);d.value.save_as(path)
   page.wait_for_function('() => !document.getElementById("history-export-download").disabled')
   if fmt=='json':assert {r['key'] for r in json.loads(path.read_text(encoding='utf-8'))['results']}=={r['key'] for r in chosen}
   elif fmt=='csv':assert len(list(csv.reader(io.StringIO(path.read_text(encoding='utf-8-sig')),delimiter=';')))==3
   else:assert load_workbook(path).active.max_row==3
  assert len(posts)==3 and all(x['selection']==chosen for x in posts)
  for w in (320,390,768,1024,1440,1680):
   page.set_viewport_size({'width':w,'height':1100});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
  page.set_viewport_size({'width':1440,'height':1100});page.screenshot(path=str(OUT/'flat-history-production.png'),full_page=True)
  assert not errors and not unexpected
 finally:b.close()
assert digest(request('/api/jobs'))==digest(jobs);assert digest(request('/api/leads'))==digest(leads)
proof={'verified':True,'saved_runs_preserved':len(jobs),'leads_preserved':len(leads),'raw_accepted_snapshots':raw,'unique_visible_points':len(expected),'hidden_duplicate_snapshots':raw-len(expected),'selected_export_rows':2,'real_formats_verified':['json','csv','xlsx'],'js_errors':errors}
(OUT/'flat-history-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
