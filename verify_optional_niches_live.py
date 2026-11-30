"""Verify exact deployed UI/API without starting collection or writing history."""
import hashlib,json,sqlite3
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
OUT=ROOT/'scratch';OUT.mkdir(exist_ok=True)
def request(path,body=None):
    headers={'Origin':BASE,'X-Repustar-Request':'1','Content-Type':'application/json'}
    req=Request(BASE+path,None if body is None else json.dumps(body).encode(),headers)
    try:
        with urlopen(req,timeout=10) as r:return r.status,json.load(r)
    except HTTPError as e:return e.code,json.load(e)
def database_snapshot():
    with sqlite3.connect('file:'+str(ROOT/'.runtime/workspace.sqlite3').replace('\\','/')+'?mode=ro',uri=True) as db:
        tables=['jobs','leads','reader_checkpoints','local_identity_meta','local_identity_jobs','local_accepted_identities']
        return {name:hashlib.sha256(json.dumps(sorted(db.execute('SELECT * FROM '+name).fetchall()),ensure_ascii=False,sort_keys=True).encode()).hexdigest() for name in tables}
def main():
    before=database_snapshot();status,jobs=request('/api/jobs');assert status==200
    assert not any(j['status'] in ('running','stopping') for j in jobs),'Do not verify or restart during live collection'
    statuses=[]
    for raw in ({'city':'Москва'},{'city':'Москва','query':''},{'city':'Москва','queries':[],'phone_required':True},{'city':'Москва','queries':['A','B']}):
        status,result=request('/api/settings/validate',{'settings':raw});assert status==200,(status,result)
        assert result['niche_count']==(2 if raw.get('queries') else 0)
        assert result['category_unrestricted']==(not bool(raw.get('queries')))
        if not raw.get('queries'):assert result['settings']['queries']==[] and result['settings']['query']==''
        statuses.append({'input':raw,'status':status,'niche_count':result['niche_count']})
    status,_=request('/api/settings/validate',{'settings':{'city':'Москва','queries':['A']*21}});assert status==400
    errors=[];posts=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        try:
            page=browser.new_page(viewport=dict(width=1440,height=1100));page.on('pageerror',lambda e:errors.append(str(e)))
            def block_start(route):
                if route.request.method=='GET':return route.continue_()
                assert route.request.method=='POST'
                body=route.request.post_data_json;posts.append(body)
                code,result=request('/api/settings/validate',{'settings':body['settings']});assert code==200
                assert result['settings']['queries']==[] and result['niche_count']==0 and result['category_unrestricted']
                route.fulfill(status=409,json={'error':'Проверка без запуска сбора'})
            page.route(BASE+'/api/jobs',block_start)
            page.goto(BASE,wait_until='networkidle')
            assert page.locator('#selected-niche-count').inner_text()=='Любая ниша'
            page.locator('#phone-required').check();page.locator('[data-query="стоматология"]').click()
            assert page.locator('#selected-niche-count').inner_text()=='Выбрано: 1 / 20'
            page.locator('#clear-niches').click();assert page.locator('#phone-required').is_checked()
            page.reload(wait_until='networkidle');assert page.locator('#phone-required').is_checked()
            assert page.locator('#selected-niche-count').inner_text()=='Любая ниша'
            page.locator('#start').click();page.wait_for_function('() => !document.querySelector("#start").disabled')
            assert len(posts)==1 and posts[0]['settings']['queries']==[] and posts[0]['settings']['phone_required']
            page.locator('#phone-required').uncheck()
            page.reload(wait_until='networkidle')
            assert page.locator('#selected-niche-count').inner_text()=='Любая ниша'
            for width in (320,390,768,1440):
                page.set_viewport_size(dict(width=width,height=1100))
                assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1')
                if width in (390,1440):page.screenshot(path=str(OUT/('optional-niches-live-'+str(width)+'.png')),full_page=True)
            assert not errors,errors
        finally:browser.close()
    assert before==database_snapshot(),'History/checkpoints/dedup changed during verification'
    status,after=request('/api/jobs');assert status==200 and after==jobs
    proof=dict(verified=True,url=BASE,validation=statuses,explicit_21_rejected=True,ui_empty_submit_intercepted=True,real_collection_started=False,history_jobs_preserved=len(jobs),history_checkpoints_leads_dedup_hashes_unchanged=True,browser_errors=errors)
    (OUT/'optional-niches-live-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False))
if __name__=='__main__':main()
