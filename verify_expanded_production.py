"""Run the user's expanded query through the actual owned UI, preserving filters.
Creates one genuine production search, no lead imports/contacts/messages/Sheets writes.
"""
from http.client import HTTPConnection
import json
from pathlib import Path
import time
from playwright.sync_api import sync_playwright,expect

ROOT=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
ORIGIN='http://127.0.0.1:8766'
def read(path):
    c=HTTPConnection('127.0.0.1',8766,timeout=5)
    try:c.request('GET',path);r=c.getresponse();assert r.status==200;return json.loads(r.read())
    finally:c.close()
old=json.loads((ROOT/'parser-user-zero-original.json').read_text(encoding='utf-8'))
before=read('/api/jobs');leads=read('/api/leads');assert not any(j['status'] in ('running','stopping') for j in before)
posts=[];errors=[]
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
        page=browser.new_page(viewport={'width':1440,'height':1040})
        page.on('pageerror',lambda e:errors.append(str(e)))
        def guard(route):
            request=route.request;assert request.url.startswith(ORIGIN+'/')
            if request.method!='GET':posts.append(request.url[len(ORIGIN):])
            route.continue_()
        page.route('**/*',guard);page.goto(ORIGIN,wait_until='networkidle')
        page.locator('#history').select_option(old['id'])
        expect(page.locator('#budget-seconds')).to_have_value(str(old['settings']['budget_seconds']))
        page.locator('#more-settings summary').click();page.locator('#discovery-passes').fill('6')
        page.locator('#start').click();expect(page.locator('#stop')).to_be_enabled(timeout=10000)
        end=time.monotonic()+110
        while True:
            jobs=read('/api/jobs');job=jobs[0]
            if job['id']!=old['id'] and job['status'] not in ('running','stopping'):break
            assert time.monotonic()<end,'Production expanded search exceeded its bounded time'
            page.wait_for_timeout(300)
        for key,value in old['settings'].items():
            if key!='discovery_passes':assert job['settings'][key]==value,(key,job['settings'][key],value)
        assert job['settings']['discovery_passes']==6
        assert job['progress']['candidates']>old['progress']['candidates'] or len(job['results'])>=job['settings']['limit'],job['summary']
        expect(page.locator('#count-candidates')).to_have_text(str(job['progress']['candidates']),timeout=10000)
        expect(page.locator('#start')).to_be_enabled(timeout=10000)
        text=page.locator('#summary').inner_text();assert 'no_matching_branch' not in text and 'branches_below_min' not in text and 'SSR' not in text
        assert posts==['/api/jobs'],posts;assert not errors,errors
        assert read('/api/leads')==leads
        after=read('/api/jobs');assert len(after)==len(before)+1
        previous={j['id']:j for j in after};assert all(previous[j['id']]==j for j in before)
        page.locator('#more-settings summary').click();page.screenshot(path=str(ROOT/'parser-expanded-production.png'),full_page=True)
    finally:browser.close()
proof={'id':job['id'],'original_id':old['id'],'original_candidates':old['progress']['candidates'],'candidates':job['progress']['candidates'],'passes':len(job['summary']['discovery']),'accepted':len(job['results']),'status':job['status'],'reason':job['summary']['reason'],'settings':job['settings'],'rejections':job['summary']['rejection_counts'],'previous_jobs_unchanged':True,'leads_unchanged':True,'browser_errors':errors,'posts':posts}
(ROOT/'parser-expanded-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(proof,ensure_ascii=False,indent=2))
