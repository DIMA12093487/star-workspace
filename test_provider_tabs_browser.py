"""TESTONLY: fully intercepted Chrome; no backend or external requests."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).parent
JOB='a'*32
SHEET='TESTONLY_sheet_123'
job={'id':JOB,'kind':'maps','status':'running','settings':{'query':'TESTONLY','city':'Москва','limit':5},'progress':{'accepted':1},'results':[{'key':'test','name':'TESTONLY Компания','phones':['+79990000000']}], 'summary':{}}
calls=[]
mode={'export':'ok','polls':0}
checks=0
def check(value,label):
 global checks
 assert value,label
 checks+=1
with sync_playwright() as p:
 browser=p.chromium.launch(channel='chrome',headless=True)
 context=browser.new_context()
 page=context.new_page()
 errors=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  path=r.request.url.split('testonly.invalid',1)[-1]
  calls.append((r.request.method,path,r.request.post_data,r.request.headers))
  if path in ['/','/simple-parser.html','/simple-parser.css','/simple-parser.js']:
   file=ROOT/'web'/('simple-parser.html' if path=='/' else path[1:])
   r.fulfill(status=200,body=file.read_bytes(),content_type={'html':'text/html','css':'text/css','js':'application/javascript'}[file.suffix[1:]])
  elif path=='/api/jobs':r.fulfill(json=[job])
  elif path=='/api/jobs/'+JOB:
   mode['polls']+=1
   r.fulfill(json={**job,'status':'completed'})
  elif path=='/api/jobs/'+JOB+'/export/google':
   mode['busy_seen']=page.locator('#export-download').is_disabled()
   import time
   time.sleep(.15)
   if mode['export']=='error':r.fulfill(status=503,json={'error':'TESTONLY service unavailable'})
   else:r.fulfill(json={'spreadsheet_id':SHEET,'spreadsheet_url':'https://docs.google.com/spreadsheets/d/'+SHEET+'/edit','verified':mode['export']!='unverified','title':'TESTONLY','rows':1,'cached':False})
  elif path.startswith('/api/jobs/'+JOB+'/export/'):
   r.fulfill(body='TESTONLY',headers={'Content-Disposition':'attachment; filename="TESTONLY.txt"'})
  elif path=='/api/registration/check':r.fulfill(json={'status':'not_found'})
  else:r.abort()
 context.route('**/*',route)
 page.goto('http://testonly.invalid/')
 page.wait_for_function("() => document.querySelector('#row-count').textContent==='1'")
 for width in [320,390,768,1440]:
  page.set_viewport_size({'width':width,'height':1000})
  for source in ['yandex','google','2gis','avito']:
   page.locator('#provider-'+source).click()
   check(page.evaluate('document.documentElement.scrollWidth<=innerWidth'),f'overflow {width} {source}')
   sizes=page.locator('.provider-tabs button').evaluate_all('(xs)=>xs.map(x=>[x.offsetWidth,x.offsetHeight])')
   check(len(set(tuple(v) for v in sizes))==1,f'equal tabs {width} {source}')
   check(page.locator('#provider-'+source).get_attribute('aria-selected')=='true','selected')
   if source!='yandex':
    check(page.locator('#job-status').inner_text()=='В разработке','placeholder status')
    check(not page.locator('#start').is_visible() and not page.locator('#export-download').is_visible(),'no placeholder actions')
 page.wait_for_timeout(1700)
 check(mode['polls']>0,'background poll continued')
 check(page.locator('#job-status').inner_text()=='В разработке','background status protected')
 check(not any('/cancel' in c[1] for c in calls),'no automatic cancellation')
 page.reload()
 check(page.locator('body').get_attribute('data-provider')=='avito','provider persisted')
 page.locator('#provider-yandex').click()
 check(page.locator('#rows').inner_text().startswith('TESTONLY'),'results preserved')
 page.locator('#rows .company-name').click()
 page.locator('.phone-check button').click()
 page.wait_for_function("() => document.querySelector('.phone-check output').textContent.includes('Не найден')")
 page.locator('#details-close').click()
 check(sum(c[1]=='/api/registration/check' for c in calls)==1,'Telegram retained')
 for fmt in ['xlsx','csv','json']:
  page.select_option('#export-format',fmt)
  with page.expect_download() as download:page.locator('#export-download').click()
  check(download.value.suggested_filename=='TESTONLY.txt',fmt+' retained')
 before=len(calls)
 page.select_option('#export-format','google')
 page.wait_for_timeout(100)
 check(len(calls)==before,'format change no request')
 page.locator('#export-download').click()
 page.wait_for_selector('#google-export-link')
 check(mode.get('busy_seen'),'busy disabled during POST')
 check(page.locator('#google-export-link').get_attribute('href')=='https://docs.google.com/spreadsheets/d/'+SHEET+'/edit','verified URL')
 check('Таблица сохранена' in page.locator('#google-export-result').inner_text(),'saved message')
 post=[c for c in calls if c[1].endswith('/export/google')][0]
 check(post[0]=='POST' and post[2]=='{}' and post[3]['x-repustar-request']=='1','protected Google POST')
 mode['export']='error'
 page.locator('#export-download').click()
 page.wait_for_function("() => document.querySelector('#error').textContent.includes('HTTP 503')")
 check(page.locator('#google-export-link').count()==0,'error no stale link')
 mode['export']='unverified'
 page.locator('#export-download').click()
 page.wait_for_function("() => document.querySelector('#error').textContent.includes('не подтвердил')")
 check(page.locator('#google-export-link').count()==0,'unverified no link')
 check(page.locator('#row-count').inner_text()=='1','export did not reset rows')
 page.set_viewport_size({'width':1440,'height':1000})
 page.screenshot(path=str(Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/provider-tabs-yandex.png')))
 check(not errors,'no browser errors: '+str(errors))
 print(json.dumps({'checks':checks,'browser_errors':errors,'google_posts':sum(c[1].endswith('/export/google') for c in calls),'polls':mode['polls'],'all_requests_intercepted':True},ensure_ascii=False))
 browser.close()
