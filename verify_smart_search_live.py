"""Bounded real A/B on the owned production UI. Never imports/sends/exports."""
import datetime,hashlib,http.client,json,sqlite3,time
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
REFERENCE='9d754a951bfd4c518095a693a15036d3'
OUT=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/star-smart-live-proof.json')
BEFORE=OUT.with_name('smart-production-before.json')

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def request(path,body=None):
    conn=http.client.HTTPConnection('127.0.0.1',8766,timeout=15)
    try:
        headers={} if body is None else {'Content-Type':'application/json','Origin':BASE,'X-Repustar-Request':'1'}
        conn.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body,ensure_ascii=False).encode(),headers)
        response=conn.getresponse();raw=response.read();data=json.loads(raw)
        if response.status not in (200,201):raise RuntimeError(str(response.status)+': '+str(data))
        return data
    finally:conn.close()
def preserve():
    before=json.loads(BEFORE.read_text(encoding='utf-8'))
    jobs=request('/api/jobs')
    current={j['id']:digest(j) for j in jobs}
    assert all(current.get(key)==value for key,value in before['jobs'].items()),'Old job data changed'
    with sqlite3.connect('file:'+(ROOT/'.runtime/workspace.sqlite3').as_posix()+'?mode=ro',uri=True) as db:
        leads={key:json.loads(data) for key,data in db.execute('SELECT id,data FROM leads')}
    assert digest(leads)==before['leads_sha256'],'Lead base changed'
    return {'old_jobs_preserved':len(before['jobs']),'leads_preserved':len(leads),'current_job_count':len(jobs)}
def wait(job):
    until=time.monotonic()+job['settings']['budget_seconds']+40
    while job['status'] in ('running','stopping'):
        if time.monotonic()>until:raise TimeoutError('Bounded production run did not finish')
        time.sleep(.7);job=request('/api/jobs/'+job['id'])
    return job

def stats(job):
    discovery=job.get('summary',{}).get('discovery',[])
    initial=datetime.datetime.fromisoformat(job['created_at'])
    finished=datetime.datetime.fromisoformat(job['finished_at'])
    counts={'root':0,'refinement':0,'network':0,'website':0}
    urls={d['url'] for d in discovery}
    for file in (ROOT/'.runtime/evidence'/job['id']).glob('*.json'):
        meta=json.loads(file.read_text(encoding='utf-8'));url=meta['url']
        kind=('root' if discovery and url==discovery[0]['url'] else 'refinement') if url in urls else ('network' if urlparse(url).hostname=='yandex.ru' else 'website')
        counts[kind]+=1
    return {'id':job['id'],'smart_search':job['settings']['smart_search'],'status':job['status'],'reason':job['summary']['reason'],'wall_seconds':round((finished-initial).total_seconds(),3),'progress':job['progress'],'rejections':job['summary'].get('rejection_counts',{}),'first_refinement_seconds':round((datetime.datetime.fromisoformat(discovery[1]['checked_at'])-initial).total_seconds(),3) if len(discovery)>1 and discovery[1].get('checked_at') else None,'search_passes':len(discovery),'spatial_passes':sum(d.get('seed',{}).get('strategy')=='spatially_spread' for d in discovery if isinstance(d.get('seed'),dict)),'http_evidence':counts,'discovery':[{'seed':d.get('seed'),'status':d['status'],'new_candidates':d.get('new_candidates',0)} for d in discovery],'errors':job.get('errors',[]),'limitations':job['summary'].get('limitations',[]),'accepted_keys':[r['key'] for r in job['results']]}

def main():
    assert not any(j['status'] in ('running','stopping') for j in request('/api/jobs')),'Another search is active'
    preserved=preserve();reference=request('/api/jobs/'+REFERENCE);settings=reference['settings'];owned=[]
    proof={'reference_job':REFERENCE,'reference_settings':settings,'sequential_live_comparison':True,'note':'Same settings and budget, not simultaneous identical upstream responses. No imported leads, messages, registration checks or Sheets writes. HTTP evidence counters differ from completion intervals, which are not pure latency.','preservation_before':preserved,'runs':[]}
    def save():OUT.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    try:
        control=request('/api/jobs',{'kind':'maps','settings':settings|{'smart_search':False}});owned.append(control['id'])
        control=wait(control);proof['runs'].append(stats(control));save();print(json.dumps({'control':proof['runs'][-1]},ensure_ascii=False),flush=True)
        # Do not retry a challenged Maps source through other URLs or identities.
        if any('captcha' in str(x).lower() or 'ограничил' in str(x).lower() for x in control.get('errors',[])):
            raise RuntimeError('Explicit source challenge; no second live run')
        browser_errors=[];unexpected=[]
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:browser_errors.append(str(e)))
                def guard(route):
                    req=route.request
                    if not req.url.startswith(BASE+'/') or req.method not in ('GET','POST') or req.method=='POST' and req.url!=BASE+'/api/jobs':
                        unexpected.append({'url':req.url,'method':req.method});route.abort();return
                    route.continue_()
                page.route('**/*',guard)
                page.goto(BASE,wait_until='networkidle');assert page.title()=='Star Parser 26.1'
                page.locator('#provider-yandex').click();page.locator('#history').select_option(REFERENCE)
                page.wait_for_function('() => !document.getElementById("history").disabled && document.getElementById("query").value === "автосервис"')
                page.locator('#more-settings').evaluate('(node)=>node.open=true')
                page.locator('#smart-search').check()
                with page.expect_response(lambda r:r.request.method=='POST' and r.url==BASE+'/api/jobs') as response:
                    page.locator('#start').click()
                response=response.value;assert response.status==201
                smart=response.json();owned.append(smart['id'])
                assert smart['settings']==settings|{'smart_search':True},'UI silently changed business filters'
                smart=wait(smart);proof['runs'].append(stats(smart));save()
                page.reload(wait_until='networkidle');page.wait_for_function('() => document.getElementById("count-candidates").textContent !== "0"')
                assert int(page.locator('#count-candidates').inner_text())==smart['progress']['candidates']
                assert int(page.locator('#row-count').inner_text())==len(smart['results'])
                assert page.locator('#smart-search').is_checked()
                for width in (1440,1024,768,390,320):
                    page.set_viewport_size({'width':width,'height':1100})
                    assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),width
                page.set_viewport_size({'width':1440,'height':1100})
                page.screenshot(path=str(OUT.with_name('star-smart-search-live.png')),full_page=True)
                proof.update(browser_errors=browser_errors,unexpected_browser_requests=unexpected,ui_settings_match=True,ui_results_match=True,responsive_widths=[1440,1024,768,390,320])
                assert not browser_errors and not unexpected
            finally:browser.close()
        proof['preservation_after']=preserve()
        assert all(r['progress']['candidates']>0 for r in proof['runs']),'Transport/dedup failed before a meaningful comparison'
        proof['verified']=True;save();print(json.dumps(proof,ensure_ascii=False),flush=True)
    finally:
        for jid in owned:
            job=request('/api/jobs/'+jid)
            if job['status'] in ('running','stopping'):request('/api/jobs/'+jid+'/cancel',{})
        save()

if __name__=='__main__':main()
