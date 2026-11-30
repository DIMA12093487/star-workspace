"""TESTONLY browser fixtures: every request intercepted; no real accounts."""
import json,unittest
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8897'
A='a'*32;B='b'*32

def row(key,name):
    return {'key':key,'name':name,'address':'TESTONLY Москва, Проверочная улица, 1','phones':['+79991234567'],'rating':3.5,'reviews':2,'category':'TESTONLY','evidence':[]}
def job(jid,query,status,rows,date):
    return {'id':jid,'kind':'maps','created_at':date,'status':status,'settings':{'query':query,'city':'Москва','limit':5,'rating_enabled':False,'reviews_max_enabled':False,'branches_enabled':False,'site_enabled':False,'reviews_enabled':False},'results':rows,'progress':{'stage':'network_verification' if status=='running' else 'finished','fetched':3,'candidates':24,'accepted':len(rows),'rejected':2},'summary':{'reason':'running' if status=='running' else 'source_exhausted','accepted':len(rows),'requested':5,'shortfall':5-len(rows),'limitations':[]},'errors':[]}

class HistoryConsoleBrowser(unittest.TestCase):
    def test_history_console_progress_and_original_registration_scope(self):
        running=job(A,'TESTONLY live','running',[row('org:101','TESTONLY latest')],'2026-10-22T12:00:00Z')
        old=job(B,'TESTONLY old','completed',[row('org:101','TESTONLY older duplicate'),row('org:202','TESTONLY old only')],'2026-10-21T12:00:00Z')
        old['summary']['rejected_samples']=[row('org:999','TESTONLY rejected')]
        state={'polls':0,'registration':[],'cancel':0,'unexpected':[]};errors=[]
        def route(route):
            req=route.request;path=urlparse(req.url).path
            def send(data):route.fulfill(status=200,content_type='application/json',body=json.dumps(data,ensure_ascii=False))
            if not req.url.startswith(BASE+'/'):state['unexpected'].append(req.url);route.abort();return
            if req.method=='GET' and path in ('/','/simple-parser.js','/simple-parser.css'):
                file='simple-parser.html' if path=='/' else path[1:]
                route.fulfill(status=200,content_type={'html':'text/html','js':'text/javascript','css':'text/css'}[file.rsplit('.',1)[1]],body=(ROOT/'web'/file).read_text(encoding='utf-8'));return
            if req.method=='GET' and path=='/api/jobs':send([running,old]);return
            if req.method=='GET' and path=='/api/jobs/'+B:send(old);return
            if req.method=='GET' and path=='/api/jobs/'+A:
                state['polls']+=1
                running['progress'].update(fetched=7,candidates=50,accepted=2)
                running['results']=[row('org:101','TESTONLY latest'),row('org:303','TESTONLY arriving')]
                send(running);return
            if req.method=='POST' and path=='/api/registration/check':state['registration'].append(req.post_data_json);send({'status':'not_found','exists':None});return
            if req.method=='POST' and path=='/api/jobs/'+A+'/cancel':state['cancel']+=1;running['status']='cancelled';running['progress']['stage']='finished';send(running);return
            state['unexpected'].append(req.method+' '+path);route.abort()
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1100});page.set_default_timeout(8000);page.route('**/*',route);page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(BASE,wait_until='networkidle')
                self.assertEqual(page.get_by_role('tab',name='Истории',exact=False).count(),1)
                page.locator('#view-history').click()
                page.wait_for_function('() => document.getElementById("all-history-rows").children.length >= 2')
                self.assertTrue(page.locator('#console').is_visible())
                self.assertFalse(page.locator('#companies').is_visible())
                history=page.locator('#all-history-rows')
                self.assertNotIn('TESTONLY older duplicate',history.inner_text());self.assertNotIn('TESTONLY rejected',history.inner_text())
                self.assertIn('TESTONLY old',history.inner_text())
                page.get_by_role('button',name='TESTONLY old only',exact=True).click()
                page.get_by_role('button',name='Проверить Telegram · +79991234567').click()
                page.wait_for_function('() => document.getElementById("details-body").textContent.includes("Не найден")')
                self.assertEqual(state['registration'][0]['job_id'],B)
                self.assertEqual(state['registration'][0]['key'],'org:202')
                page.locator('#details-close').click()
                page.wait_for_function('() => document.getElementById("all-history-rows").children.length === 3')
                self.assertEqual(page.locator('#view-history').get_attribute('aria-selected'),'true')
                self.assertIn('50',page.locator('#log-content').inner_text())
                boxes={key:page.locator(selector).bounding_box() for key,selector in [('table','.companies-panel'),('console','#console')]}
                self.assertGreaterEqual(boxes['console']['x'],boxes['table']['x']+boxes['table']['width']-1)
                page.locator('#history').select_option(B)
                page.wait_for_function('() => document.getElementById("query").value === "TESTONLY old" && !document.getElementById("history").disabled')
                before=state['polls']
                page.wait_for_function('() => document.getElementById("console-target").textContent.includes("TESTONLY live")')
                self.assertFalse(page.locator('#stop').is_disabled())
                page.locator('#stop').click()
                page.wait_for_function('() => document.getElementById("console-status").textContent.includes("Остановлен")')
                self.assertEqual(state['cancel'],1)
                self.assertEqual(page.locator('#history').input_value(),B)
                self.assertIn('поиск',page.locator('#export-download').inner_text().lower())
                for width in (1440,1280,1024,768,390,320):
                    page.set_viewport_size({'width':width,'height':1100})
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width)
                    self.assertTrue(page.locator('#console').is_visible())
                page.set_viewport_size({'width':390,'height':1100})
                table=page.locator('.companies-panel').bounding_box();console=page.locator('#console').bounding_box()
                self.assertGreaterEqual(console['y'],table['y']+table['height']-1)
                page.locator('#view-companies').click();self.assertTrue(page.locator('#console').is_visible())
                page.locator('#provider-google').click();self.assertFalse(page.locator('#console').is_visible())
                self.assertEqual(errors,[]);self.assertEqual(state['unexpected'],[])
            finally:browser.close()

if __name__=='__main__':unittest.main()
