"""Read-only production browser UI and real selected downloads; no source/outreach."""
import csv,io,json
from pathlib import Path
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
        page=browser.new_page(viewport={'width':1440,'height':1050});errors=[];posts=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda req:posts.append(req.url) if req.method=='POST' else None)
        page.goto(BASE);page.locator('#view-history').click()
        checks=page.locator('#all-history-rows input[type=checkbox]');checks.first.wait_for()
        count=min(2,checks.count());assert count==2
        expected=[]
        for i in range(count):
            check=checks.nth(i);expected.append({'job_id':check.get_attribute('data-job-id'),'key':check.get_attribute('data-key')});check.check()
        files={}
        for fmt in ('xlsx','csv','json'):
            page.locator('#history-export-format').select_option(fmt)
            with page.expect_download() as info:page.locator('#history-export-download').click()
            payload=Path(info.value.path()).read_bytes();files[fmt]=len(payload)
            (ROOT/'scratch'/('two-phase-selected.'+fmt)).write_bytes(payload)
            if fmt=='json':
                result=json.loads(payload);assert len(result['results'])==2
                assert {r['key'] for r in result['results']}=={r['key'] for r in expected}
            elif fmt=='xlsx':
                wb=load_workbook(io.BytesIO(payload));assert wb.active.max_row==3 and wb.active.max_column==14;wb.close()
            else:assert len(list(csv.reader(io.StringIO(payload.decode('utf-8-sig')),delimiter=';')))==3
        assert len(posts)==3 and all(url.endswith('/api/exports/selected') for url in posts)
        widths=[]
        for width in (320,390,768,1440):
            page.set_viewport_size({'width':width,'height':1050});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width;widths.append(width)
        assert not errors,errors
        for name in ('simple-parser.js','simple-parser.css'):
            response=page.request.get(BASE+'/'+name);assert response.ok
            assert response.text().replace('\r\n','\n')==(ROOT/'web'/name).read_text(encoding='utf-8').replace('\r\n','\n')
        page.locator('#view-companies').click();page.set_viewport_size({'width':1440,'height':1050})
        screenshot=ROOT/'scratch/two-phase-production-ui.png';page.screenshot(path=str(screenshot),full_page=True)
        proof={'verified':True,'saved_rows_selected':expected,'downloaded_formats':files,'rows_each':2,'post_routes':posts,'widths_without_page_overflow':widths,'live_assets_exact':True,'page_errors':errors,'screenshot':str(screenshot)}
        (ROOT/'scratch/two-phase-ui-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(proof,ensure_ascii=False))
    finally:browser.close()
