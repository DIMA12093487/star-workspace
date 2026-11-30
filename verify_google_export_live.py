"""Explicit live Google export acceptance on the owned production loopback server.
Creates ONE real export for a saved genuine job; repeated click must reuse it.
No lead imports, messages, sharing changes, base writes, or fixture companies.
"""
import argparse
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
import google_export as g

ORIGIN='http://127.0.0.1:8766'
SCRATCH=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def read(path):
    c=HTTPConnection('127.0.0.1',8766,timeout=8)
    try:c.request('GET',path);r=c.getresponse();data=json.loads(r.read());assert r.status==200;return data
    finally:c.close()
def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--job-id');args=ap.parse_args()
    jobs=read('/api/jobs');leads=read('/api/leads')
    job=next(j for j in jobs if (not args.job_id or j['id']==args.job_id) and j.get('results') and not j['settings']['query'].startswith('TESTONLY') and all(not r.get('name','').startswith('TESTONLY') for r in j['results']))
    assert not any(j['status'] in ('running','stopping') for j in jobs),'Wait until current search ends'
    posts=[];errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        try:
            page=browser.new_page(viewport={'width':1440,'height':1040})
            page.on('pageerror',lambda e:errors.append(str(e)))
            def guard(route):
                req=route.request
                assert req.url.startswith(ORIGIN+'/'),'No external browser requests in this test'
                if req.method!='GET':posts.append(req.url[len(ORIGIN):])
                route.continue_()
            page.route('**/*',guard);page.goto(ORIGIN,wait_until='networkidle')
            page.locator('#history').select_option(job['id'])
            expect(page.locator('#rows tr')).to_have_count(len(job['results']))
            page.locator('#export-format').select_option('google')
            assert not posts,'Selecting Google format must not create a table'
            endpoint='/api/jobs/'+job['id']+'/export/google'
            def click_export():
                with page.expect_response(lambda r:r.url==ORIGIN+endpoint and r.request.method=='POST',timeout=125000) as ev:page.locator('#export-download').click()
                response=ev.value;value=response.json();assert response.status==200,value;assert value.get('verified') is True,value
                expect(page.locator('a[href="'+value['spreadsheet_url']+'"]')).to_be_visible(timeout=10000)
                return value
            first=click_export();second=click_export()
            assert first['spreadsheet_id']==second['spreadsheet_id']
            assert second['cached'] is True
            assert first['rows']==len(g._table(job))-1
            document=g.run_worker({'action':'read','spreadsheet_id':first['spreadsheet_id'],'row_count':first['rows']+1})
            g.verify_sheet(document,first['spreadsheet_id'],g._table(job),first['title'])
            assert not errors,errors;assert posts==[endpoint,endpoint],posts
            page.screenshot(path=str(SCRATCH/'parser-google-export-live.png'),full_page=True)
        finally:browser.close()
    assert digest(read('/api/jobs'))==digest(jobs),'Saved jobs changed during acceptance'
    assert digest(read('/api/leads'))==digest(leads),'Saved leads changed during acceptance'
    proof={'job_id':job['id'],'query':job['settings']['query'],'result_count':len(job['results']),'first':first,'repeat':second,'independent_readback':True,'jobs_unchanged':True,'leads_unchanged':True,'browser_errors':errors,'explicit_posts':posts,'sharing_changed':False}
    (SCRATCH/'parser-google-export-live-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
