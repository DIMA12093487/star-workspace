"""New optional-contact/two-phase UI contract. Local static server; API fixtures only."""
import copy
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import unittest
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
A='a'*32
class TwoPhaseBrowser(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  class Quiet(SimpleHTTPRequestHandler):
   def log_message(self,*args):pass
  cls.server=ThreadingHTTPServer(('127.0.0.1',0),partial(Quiet,directory=str(ROOT/'web')))
  cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
 @classmethod
 def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.thread.join()
 def test_phases_optional_contacts_registration_manual_and_history(self):
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True)
   try:
    page=browser.new_page(viewport={'width':1440,'height':1050});errors=[];requests=[];posts=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    row={'key':'p','org_id':'101','name':'TESTONLY pending','preparation_status':'pending','phones':['+7 (999) 000-00-00'],'registration_checks':[{'provider':'telegram','status':'skipped','reason':'budget_exhausted','exists':None,'company_identity_verified':False},{'provider':'whatsapp','status':'confirmed','exists':True,'company_identity_verified':False},{'provider':'vk','status':'not_found','exists':False,'company_identity_verified':False}]}
    job={'id':A,'kind':'maps','status':'running','settings':{'query':'TESTONLY','limit':10},'progress':{'stage':'collecting','shortlisted':2,'prepared':0,'accepted':0},'summary':{},'results':[row,{'key':'q','org_id':'102','name':'TESTONLY partial','preparation_status':'partial'}]}
    original=copy.deepcopy(job)
    def api(route):
     path=route.request.url.split('/api/',1)[1];requests.append(path)
     if path=='exports/selected':
      data=route.request.post_data_json;posts.append(data)
      if data['format']=='google':route.fulfill(json={'verified':True,'spreadsheet_id':'TESTONLY','spreadsheet_url':'https://docs.google.com/spreadsheets/d/TESTONLY/edit'})
      else:route.fulfill(body=b'TESTONLY selected',headers={'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="selected.'+data['format']+'"'})
      return
     if path=='registration/check':posts.append(route.request.post_data_json);route.fulfill(json={'status':'not_found','exists':None});return
     if route.request.method=='POST':posts.append(route.request.post_data_json);route.fulfill(json=job);return
     route.fulfill(json=[job] if path=='jobs' else job)
    page.route('**/api/**',api)
    page.add_init_script("localStorage.setItem('repustar.simple.draft.v1',JSON.stringify({query:'TESTONLY',queries:['TESTONLY'],phone_required:true,telegram_required:true,whatsapp_required:true,email_required:true,site_enabled:true,site_mode:'with',_coverage_version:3}))")
    page.goto(f'http://127.0.0.1:{self.server.server_port}/simple-parser.html')
    page.wait_for_function("() => document.getElementById('rows').children.length===2")
    self.assertIn('отобрано 2 из 10',page.locator('#progress-label').inner_text())
    self.assertEqual(page.locator('#phone-required,#site-enabled,#site-mode,#telegram-required,#whatsapp-required,#email-required').count(),0)
    text=page.locator('#rows').inner_text();self.assertIn('ожидает подготовки',text);self.assertIn('подготовлено частично',text);self.assertIn('WA не найден в источниках',text)
    self.assertNotIn('Без WA',text);self.assertNotIn('Без TG',text)
    job['progress'].update(stage='preparing',prepared=1)
    page.wait_for_function("() => document.getElementById('progress-label').textContent.includes('подготовлено 1 из 2')")
    page.locator('#rows .company-name').first.click()
    text=page.locator('#details-body').inner_text();self.assertIn('Проверки регистрации',text);self.assertIn('лимит времени',text);self.assertIn('принадлежность компании не подтверждена',text);self.assertIn('не доказывает отсутствие',text)
    self.assertEqual(posts,[])
    page.get_by_text('Проверить Telegram по номеру',exact=True).click();page.get_by_role('button',name='Проверить Telegram · +7 (999) 000-00-00',exact=True).click()
    page.wait_for_function("() => document.getElementById('details-body').textContent.includes('Не найден —')")
    self.assertEqual(posts,[{'source':'job','job_id':A,'key':'p','provider':'telegram','phone':'+7 (999) 000-00-00'}])
    page.locator('#details-close').click();job['progress']['stage']='registration'
    page.wait_for_function("() => document.getElementById('progress-label').textContent.includes('Проверка регистрации')")
    page.locator('#view-history').click();self.assertEqual(page.locator('#all-history-rows tr').count(),2)
    page.locator('#all-history-rows input').first.check();self.assertIn('1',page.locator('#history-selected-count').inner_text())
    for fmt in ['xlsx','csv','json','google']:
     page.locator('#history-export-format').select_option(fmt)
     if fmt=='google':page.locator('#history-export-download').click();page.locator('#history-export-result a').wait_for()
     else:
      with page.expect_download() as info:page.locator('#history-export-download').click()
      self.assertEqual(Path(info.value.path()).read_bytes(),b'TESTONLY selected')
     self.assertEqual(posts[-1],{'format':fmt,'selection':[{'job_id':A,'key':'p'}]})
    page.locator('#view-console').click();self.assertIn('shortlisted',page.locator('#log-content').inner_text())
    for width in [320,390,768,1440]:
     page.set_viewport_size({'width':width,'height':1050});self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
    self.assertEqual(errors,[]);self.assertEqual(sum(x=='registration/check' for x in requests),1)
    page.locator('#view-companies').click();page.screenshot(path=str(Path(__import__('os').environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'hermes/cache/scratch/two-phase-desktop.png'),full_page=True)
    self.assertEqual(original['results'],job['results'])
    job['status']='completed';page.reload();page.wait_for_function("() => document.getElementById('start').disabled===false")
    page.locator('#start').click();page.wait_for_timeout(150)
    settings=posts[-1]['settings']
    for key in ['phone_required','telegram_required','whatsapp_required','email_required','site_enabled']:self.assertIs(settings[key],False)
    self.assertEqual(settings['site_mode'],'any');self.assertEqual(errors,[])
   finally:browser.close()
if __name__=='__main__':unittest.main(verbosity=2)
