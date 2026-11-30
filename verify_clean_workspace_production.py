"""Read-only production UI acceptance; only local selected-file exports may POST."""
import io,json,re,sqlite3,hashlib,csv
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
JOB='e7576faab64241c49dff0e7c5939e171'

def fingerprint():
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True)
    result={t:{key:hashlib.sha256(raw.encode()).hexdigest() for key,raw in db.execute('SELECT '+('job_id' if t=='reader_checkpoints' else 'id')+',data FROM '+t)} for t in ('jobs','leads','reader_checkpoints')};db.close();return result

def main():
    before=fingerprint()
    with urlopen(BASE+'/api/jobs',timeout=5) as r:jobs=json.load(r)
    assert not any(j['status'] in ('running','stopping') for j in jobs)
    target=next(j for j in jobs if j['id']==JOB);assert len(target['results'])==10
    with urlopen(BASE+'/api/google/auth/status',timeout=5) as r:auth=json.load(r)
    assert set(auth)=={'phase','connected','message'} and 'authorization_url' not in auth
    posts=[];blocked=[];errors=[];downloads=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        try:
            page=browser.new_page(viewport={'width':1440,'height':1050},accept_downloads=True)
            page.on('pageerror',lambda e:errors.append(str(e)))
            def guard(route):
                req=route.request
                if not req.url.startswith(BASE+'/'):blocked.append({'method':req.method,'url':req.url});route.abort();return
                if req.method!='GET':
                    if req.url==BASE+'/api/exports/selected' and req.method=='POST':
                        payload=req.post_data_json
                        assert payload.get('format') in ('xlsx','csv','json') and len(payload.get('selection',[]))==2
                        posts.append({'path':'/api/exports/selected','format':payload['format'],'selected':2});route.continue_();return
                    blocked.append({'method':req.method,'url':req.url});route.abort();return
                route.continue_()
            page.route('**/*',guard)
            page.add_init_script("localStorage.setItem('repustar.simple.provider','yandex')")
            page.goto(BASE);page.wait_for_function('document.querySelectorAll("#rows tr").length===10')
            for selector in ('#export-format','#export-download','#google-export-result'):
                assert page.locator(selector).count()==0,selector
            visible=page.locator('#rows').inner_text()
            for text in ('подготовлено','ожидает подготовки','нет публичной ссылки','принадлежность компании','rate_limited'):
                assert text not in visible.lower(),text
            assert page.locator('#google-auth-connect').is_visible()
            page.locator('#query').fill('TESTONLY не запускать');page.locator('#query').press('Enter')
            assert page.locator('#selected-niches').inner_text().count('TESTONLY не запускать')==1
            page.locator('#query').fill('TESTONLY вторая');page.locator('#query-add').click()
            assert 'TESTONLY вторая' in page.locator('#selected-niches').inner_text()
            assert page.locator('#query').input_value()==''
            for index in range(10):
                page.locator('#rows .company-name').nth(index).click()
                body=page.locator('#details').inner_text()
                for text in ('Подготовлено частично','Проверки регистрации','Проверить Telegram по номеру','Источники и проверки','принадлежность компании'):
                    assert text.lower() not in body.lower(),(index,text)
                page.locator('#details-close').click()
            page.locator('#view-history').click()
            for checkbox in page.locator('#all-history-rows input[type=checkbox]').all()[:2]:checkbox.check()
            assert '2' in page.locator('#history-selected-count').inner_text()
            for fmt in ('xlsx','csv','json'):
                page.locator('#history-export-format').select_option(fmt)
                with page.expect_download(timeout=15000) as event:page.locator('#history-export-download').click()
                download=event.value;raw=Path(download.path()).read_bytes()
                if fmt=='xlsx':
                    book=load_workbook(io.BytesIO(raw),read_only=True);rows=list(book.active.iter_rows(values_only=True));assert len(rows)==3
                elif fmt=='csv':
                    rows=list(csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter=';'));assert len(rows)==3
                else:
                    data=json.loads(raw);assert len(data['results'])==2
                downloads.append({'format':fmt,'bytes':len(raw),'selected_rows':2})
            widths=[]
            for width in (320,390,768,1024,1440):
                page.set_viewport_size({'width':width,'height':1050})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
                widths.append(width)
            page.locator('#view-companies').click();page.set_viewport_size({'width':1440,'height':1050})
            page.screenshot(path=str(ROOT/'scratch/clean-workspace-production.png'),full_page=True)
            assert not errors and not blocked,(errors,blocked)
        finally:browser.close()
    after=fingerprint();assert before==after,'Read-only acceptance changed jobs/leads/checkpoints'
    proof={'verified':True,'visible_companies':10,'history_only_downloads':downloads,'google_auth_state':auth['phase'],'google_login_not_started':True,'account_probes_not_started':True,'new_search_not_started':True,'ui_errors':errors,'blocked_requests':blocked,'widths_without_page_overflow':widths,'unchanged':{k:len(v) for k,v in after.items()}}
    (ROOT/'scratch/clean-workspace-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False))
if __name__=='__main__':main()
