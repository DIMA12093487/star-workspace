"""GET-only real production UI acceptance after unified parser changes."""
import hashlib,http.client,json
from pathlib import Path
from playwright.sync_api import sync_playwright
BASE='http://127.0.0.1:8766';S=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def get(path):
 c=http.client.HTTPConnection('127.0.0.1',8766,timeout=10)
 try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
 finally:c.close()
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
before=get('/api/jobs');leads=get('/api/leads');errors=[];unexpected=[]
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True)
 try:
  page=b.new_page(viewport={'width':1440,'height':1100});page.on('pageerror',lambda e:errors.append(str(e)))
  def guard(r):
   req=r.request
   if req.method!='GET' or not req.url.startswith(BASE+'/'):unexpected.append(req.method+' '+req.url);r.abort();return
   r.continue_()
  page.route('**/*',guard);page.goto(BASE,wait_until='networkidle');page.wait_for_function('() => !document.getElementById("history").disabled && document.getElementById("history").options.length>0')
  assert page.title()=='Star Parser 26.1'
  assert page.locator('#niche-presets button').count()==8
  for id in ('rating-min','rating-max','reviews-min','reviews-max','site-enabled','phone-required','telegram-required','whatsapp-required','email-required','until-target'):assert page.locator('#'+id).count()==1,id
  assert page.locator('#weak-enabled').count()==0
  for id in ('view-companies','view-history','view-console'):assert page.locator('#'+id).count()==1
  page.locator('#view-console').click();assert page.locator('#console').is_visible();assert not page.locator('#companies').is_visible()
  log=page.locator('#log-content').inner_text();snapshot=json.loads(log.splitlines()[-1]);assert snapshot['job_id']==before[0]['id'];assert snapshot['summary']['reason']==before[0]['summary']['reason'];assert snapshot['settings']['query']==before[0]['settings']['query']
  page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.TESTONLYCopy=value}}})")
  page.locator('#copy-log').click();page.wait_for_function('() => !!window.TESTONLYCopy');copied=page.evaluate('window.TESTONLYCopy');assert json.loads(copied.splitlines()[-1])['job_id']==before[0]['id']
  with page.expect_download() as info:page.locator('#download-log').click()
  download=info.value;download.save_as(S/'unified-parser-diagnostics.log');assert json.loads((S/'unified-parser-diagnostics.log').read_text(encoding='utf-8').splitlines()[-1])['job_id']==before[0]['id']
  page.locator('#view-companies').click();page.screenshot(path=str(S/'unified-parser-production.png'),full_page=True)
  page.locator('#history').select_option('f0d63bf05fb74a1e9284c12f61c0f4ff');page.wait_for_function('() => document.getElementById("rows").children.length===2')
  assert page.locator('#rows .branch-count').all_text_contents()==['≥6','≥6']
  assert '1) +' in page.locator('#rows').inner_text()
  assert 'Без Почты' in page.locator('#rows').inner_text();assert 'Без TG' in page.locator('#rows').inner_text();assert 'Без WA' in page.locator('#rows').inner_text();assert 'Без VK' in page.locator('#rows').inner_text()
  page.locator('#view-history').click();assert page.locator('#all-history').is_visible();assert not page.locator('#console').is_visible()
  for width in (320,390,768,1024,1440,1680):
   page.set_viewport_size({'width':width,'height':1100});assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width
   ys=page.locator('.tabs [role=tab]').evaluate_all('ns=>ns.map(n=>n.getBoundingClientRect().top)');assert max(ys)-min(ys)<2,width
  page.set_viewport_size({'width':1440,'height':1100});page.locator('#view-companies').click();page.screenshot(path=str(S/'unified-parser-production-results.png'),full_page=True)
  page.locator('#view-console').click();page.screenshot(path=str(S/'unified-parser-production-console.png'),full_page=True)
  assert errors==[] and unexpected==[]
 finally:b.close()
assert digest(get('/api/jobs'))==digest(before);assert digest(get('/api/leads'))==digest(leads)
proof={'verified':True,'GET_only':True,'preserved_jobs':len(before),'preserved_leads':len(leads),'ranges_and_five_contact_flags':True,'three_tabs':True,'copy_log_matches_selected_monitored_job':True,'old_saved_real_company_contacts_branches_verified':True,'responsive_widths':[320,390,768,1024,1440,1680],'browser_errors':errors,'unexpected_requests':unexpected}
(S/'unified-parser-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=False))
