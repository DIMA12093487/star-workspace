"""Read-only final UI/download verification of the genuine accepted job."""
import csv,hashlib,http.client,json,math,sqlite3
from pathlib import Path
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parent
SCRATCH=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
proof_file=SCRATCH/'star-smart-live-proof.json'
proof=json.loads(proof_file.read_text(encoding='utf-8'));jid=proof['runs'][-1]['id']
conn=http.client.HTTPConnection('127.0.0.1',8766,timeout=10);conn.request('GET','/api/jobs/'+jid);response=conn.getresponse();assert response.status==200;job=json.loads(response.read());conn.close()
assert job['settings']['smart_search'] is True and len(job['results'])==2
errors=[];unexpected=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True)
    try:
        page=browser.new_page(viewport={'width':1440,'height':1100},accept_downloads=True)
        page.on('pageerror',lambda error:errors.append(str(error)))
        def guard(route):
            req=route.request
            if req.method!='GET' or not req.url.startswith('http://127.0.0.1:8766/'):
                unexpected.append({'method':req.method,'url':req.url});route.abort();return
            route.continue_()
        page.route('**/*',guard)
        page.goto('http://127.0.0.1:8766/',wait_until='networkidle')
        page.wait_for_function('() => document.getElementById("rows").children.length===2')
        assert page.title()=='Star Parser 26.1'
        assert page.locator('#rows tr').nth(1).locator('.rating-cell strong').inner_text()=='3,9'
        page.locator('#rows tr').nth(1).locator('.company-name').click()
        assert 'Рейтинг: 3,9' in page.locator('#details-body').inner_text()
        assert '3.900000095' not in page.locator('#details-body').inner_text()
        page.locator('#details-close').click()
        for fmt in ('xlsx','csv','json'):
            page.locator('#export-format').select_option(fmt)
            with page.expect_download() as task:page.locator('#export-download').click()
            task.value.save_as(str(SCRATCH/('star-smart-results.'+fmt)))
        payload=json.loads((SCRATCH/'star-smart-results.json').read_text(encoding='utf-8'))
        assert payload['settings']['smart_search'] is True
        assert [r['key'] for r in payload['results']]==[r['key'] for r in job['results']]
        assert payload['results'][1]['rating']==job['results'][1]['rating']
        with (SCRATCH/'star-smart-results.csv').open(encoding='utf-8-sig',newline='') as file:rows=list(csv.reader(file,delimiter=';'))
        assert len(rows)==3 and len(rows[0])==14
        book=load_workbook(SCRATCH/'star-smart-results.xlsx',data_only=False)
        try:
            sheet=book.active;assert (sheet.max_row,sheet.max_column)==(3,14)
            for i,row in enumerate(job['results'],2):
                assert sheet.cell(i,1).value==row['name']
                # XLSX XML decimal serialization may differ by a single ULP;
                # JSON above is the exact machine-value preservation check.
                assert math.isclose(sheet.cell(i,8).value,row['rating'],rel_tol=0,abs_tol=1e-12) and sheet.cell(i,8).data_type=='n'
                assert sheet.cell(i,5).data_type=='s'
        finally:book.close()
        for width in (1440,1024,768,390,320):
            page.set_viewport_size({'width':width,'height':1100})
            assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width
        page.set_viewport_size({'width':1440,'height':1100})
        page.locator('#export-format').select_option('xlsx')
        page.screenshot(path=str(SCRATCH/'star-smart-search-live.png'),full_page=True)
        assert not errors and not unexpected
    finally:browser.close()
proof.update(final_ui_verified=True,download_readback={'xlsx':2,'csv':2,'json':2},rating_display='3,9',raw_rating_precision_preserved=True,final_ui_browser_errors=errors,final_ui_unexpected_requests=unexpected)
proof_file.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:proof[k] for k in ('final_ui_verified','download_readback','rating_display','raw_rating_precision_preserved','final_ui_browser_errors','final_ui_unexpected_requests')},ensure_ascii=False))
