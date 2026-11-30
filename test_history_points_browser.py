"""TESTONLY: intercepted local frontend; no server, DB or external requests."""
import json, unittest
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8897'
A='a'*32; B='b'*32

def point(key,org,name,**extra):
    return dict(key=key,org_id=org,name='TESTONLY '+name,address='Москва, TESTONLY '+key,chain_id='same-chain',city='Москва',site='https://example.com',maps_url='https://yandex.ru/maps/org/'+str(org)+'/',rating=3.2,reviews=4,phones=['+79991234567'],**extra)
def job(jid,date,rows,status='completed'):
    return dict(id=jid,kind='maps',created_at=date,results=rows,status=status,settings=dict(query='TESTONLY query',city='Москва',limit=5),progress={},summary={})

class HistoryPointsBrowser(unittest.TestCase):
    def test_points_selection_exports_tabs_poll_and_widths(self):
        old=job(A,'2026-10-21',[point('old','101','old',emails=['old@example.com']),point('second','202','same chain'),point('excluded','303','excluded',excluded=True)])
        new=job(B,'2026-10-22',[point('new','101','latest')],'running')
        state={'polls':0,'posts':[],'registration':[],'unexpected':[]};errors=[]
        def route(r):
            req=r.request; path=urlparse(req.url).path
            def send(data):r.fulfill(status=200,content_type='application/json',body=json.dumps(data))
            if not req.url.startswith(BASE+'/'):state['unexpected'].append(req.url);r.abort();return
            if path in ('/','/simple-parser.js','/simple-parser.css'):
                f='simple-parser.html' if path=='/' else path[1:]
                r.fulfill(status=200,content_type={'html':'text/html','js':'text/javascript','css':'text/css'}[f.rsplit('.',1)[1]],body=(ROOT/'web'/f).read_text(encoding='utf-8'));return
            if path=='/api/jobs':send([new,old,job('c'*32,'2026-10-23',None,'failed')]);return
            if path=='/api/jobs/'+B:
                state['polls']+=1;new['results'][0]['reviews']=5;send(new);return
            if path=='/api/registration/check':state['registration'].append(req.post_data_json);send({'status':'not_found'});return
            if path=='/api/exports/selected':
                data=req.post_data_json;state['posts'].append(data)
                if data['format']=='google':send(dict(verified=True,spreadsheet_id='TESTONLY',spreadsheet_url='https://docs.google.com/spreadsheets/d/TESTONLY/edit'))
                else:r.fulfill(status=200,content_type='application/octet-stream',body='TESTONLY')
                return
            state['unexpected'].append(path);r.abort()
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1100});page.set_default_timeout(6000);page.route('**/*',route);page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(BASE);page.locator('#view-history').click();rows=page.locator('#all-history-rows tr')
                self.assertEqual(rows.count(),2);self.assertEqual(page.locator('#history-row-count').inner_text(),'2')
                self.assertNotIn('old@example.com',page.locator('#all-history-rows').inner_text());self.assertEqual(page.locator('.history-job').count(),0)
                self.assertTrue(page.locator('#history-export-download').is_disabled());self.assertEqual(page.locator('#history-export-format option').count(),4)
                page.locator('#query').fill('TESTONLY draft stays');page.locator('#all-history-rows input[data-key="second"]').check()
                for tab in ('console','companies','history'):page.locator('#view-'+tab).click()
                page.wait_for_timeout(1700);self.assertGreater(state['polls'],0)
                self.assertTrue(page.locator('#all-history-rows input[data-key="second"]').is_checked());self.assertEqual(page.locator('#query').input_value(),'TESTONLY draft stays')
                for fmt in ('xlsx','csv','json','google'):
                    page.locator('#history-export-format').select_option(fmt);page.locator('#history-export-download').click();page.wait_for_function('() => !document.querySelector("#history-export-download").disabled')
                self.assertEqual(len(state['posts']),4)
                for payload in state['posts']:self.assertEqual(payload['selection'],[{'job_id':A,'key':'second'}])
                page.get_by_role('button',name='TESTONLY same chain',exact=True).click();page.locator('#details-body summary').first.click();page.locator('#details-body .phone-check button').click();page.wait_for_timeout(100)
                self.assertEqual(state['registration'][0]['job_id'],A);page.locator('#details-close').click()
                for width in (320,390,768,1024,1280,1440,1680):
                    page.set_viewport_size({'width':width,'height':1100});self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
                out=ROOT/'evidence';out.mkdir(exist_ok=True)
                page.screenshot(path=str(out/'history-points-1680.png'),full_page=True)
                page.set_viewport_size({'width':320,'height':1100});page.screenshot(path=str(out/'history-points-320.png'),full_page=True)
                page.locator('#all-history-rows input[data-key="second"]').uncheck();self.assertTrue(page.locator('#history-export-download').is_disabled())
                self.assertEqual(errors,[]);self.assertEqual(state['unexpected'],[])
            finally:browser.close()

    def test_empty_and_failed_jobs_have_no_points(self):
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page()
                def route(r):
                    path=urlparse(r.request.url).path
                    if path=='/api/jobs':r.fulfill(status=200,content_type='application/json',body=json.dumps([job(A,'2026-10-22',None,'failed')]));return
                    f='simple-parser.html' if path=='/' else path[1:]
                    if f not in ('simple-parser.html','simple-parser.js','simple-parser.css'):r.abort();return
                    r.fulfill(status=200,content_type={'html':'text/html','js':'text/javascript','css':'text/css'}[f.rsplit('.',1)[1]],body=(ROOT/'web'/f).read_text(encoding='utf-8'))
                page.route('**/*',route);page.goto(BASE);page.locator('#view-history').click();self.assertTrue(page.locator('#history-empty').is_visible());self.assertTrue(page.locator('#history-export-download').is_disabled());self.assertEqual(page.locator('#history-row-count').inner_text(),'0')
            finally:browser.close()
if __name__=='__main__':unittest.main()
