"""Production UI acceptance: original business filters, optional contacts, one live job.
No outreach, imports, Google writes, bypasses or alternate source sessions.
"""
import csv,hashlib,io,json,sqlite3,time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
CHECKPOINT=ROOT/'scratch/two-phase-live-job-id.json'
PROOF=ROOT/'scratch/two-phase-live-proof.json'
def get(path):
    with urlopen(BASE+path,timeout=10) as response:return json.load(response)
def hashes():
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    result={table:{k:hashlib.sha256(v.encode()).hexdigest() for k,v in db.execute('SELECT id,data FROM '+table)} for table in ('jobs','leads')};db.close();return result

def main():
    before=json.loads((ROOT/'scratch/two-phase-before.json').read_text(encoding='utf-8'))['hashes']
    if CHECKPOINT.exists():
        checkpoint=json.loads(CHECKPOINT.read_text(encoding='utf-8'));job_id=checkpoint['job_id'];ui=checkpoint['ui']
    else:
        jobs=get('/api/jobs');assert not any(j['status'] in ('running','stopping') for j in jobs)
        original=next(j for j in jobs if j['id']=='7aa32471bada44cbbfd19291582c6c1d')
        stale=original['settings']|dict(_coverage_version=3,phone_required=True,telegram_required=True,whatsapp_required=True,email_required=True,site_enabled=True,site_mode='with')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1050});errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.add_init_script('localStorage.setItem("repustar.simple.draft.v1",'+json.dumps(json.dumps(stale,ensure_ascii=False))+')')
                page.goto(BASE);page.wait_for_function('document.getElementById("start").disabled===false')
                controls=page.locator('#phone-required,#telegram-required,#whatsapp-required,#email-required,#site-enabled,#site-mode').count();assert controls==0
                with page.expect_response(lambda r:r.url==BASE+'/api/jobs' and r.request.method=='POST') as response:
                    page.locator('#start').click()
                created=response.value.json();assert response.value.status==201,created
                sent=response.value.request.post_data_json['settings']
                for key in ('phone_required','telegram_required','whatsapp_required','email_required','site_enabled'):assert sent[key] is False,key
                for key in ('rating_enabled','rating_min','rating_max','reviews_enabled','reviews_min','reviews_max_enabled','branches_enabled','branches_min','branches_max'):
                    assert sent[key]==original['settings'][key],(key,sent[key],original['settings'][key])
                assert sent['limit']==10 and sent['budget_seconds']==600 and len(sent['queries'])==13
                assert not errors,errors
                job_id=created['id'];ui={'contact_filter_controls':controls,'stale_contact_flags_cleared':True,'business_filters_preserved':True,'actual_settings':sent,'page_errors':errors}
                CHECKPOINT.write_text(json.dumps({'job_id':job_id,'ui':ui},ensure_ascii=False,indent=2),encoding='utf-8')
                print(json.dumps({'event':'started_live_ui','job_id':job_id,'niches':13,'goal':10,'budget_seconds':600},ensure_ascii=False),flush=True)
            finally:browser.close()
    deadline=time.monotonic()+650;snapshots=[];last=None
    while True:
        job=get('/api/jobs/'+job_id)
        p=job['progress'];signature=(job['status'],p.get('stage'),p.get('shortlisted'),p.get('prepared'))
        if signature!=last:
            snapshot={'status':job['status'],'stage':p.get('stage'),'reviewed':p.get('reviewed'),'shortlisted':p.get('shortlisted'),'prepared':p.get('prepared'),'fetched':p.get('fetched'),'elapsed_seconds':p.get('elapsed_seconds')};snapshots.append(snapshot);print(json.dumps(snapshot,ensure_ascii=False),flush=True);last=signature
        if job['status'] not in ('running','stopping'):break
        if time.monotonic()>=deadline:raise RuntimeError('Job exceeded verification deadline; inspect/cancel this exact job, do not repeat create')
        time.sleep(2)
    after=hashes()
    assert all(after[table].get(k)==v for table in ('jobs','leads') for k,v in before[table].items())
    assert len(after['jobs'])==len(before['jobs'])+1 and after['leads']==before['leads']
    assert after['jobs'][job_id]==hashlib.sha256(json.dumps(job,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    for row in job['results']:
        assert 0<row['rating']<=job['settings']['rating_max']
        assert row['preparation_status'] in ('pending','ready','partial')
        assert 'registration_checks' in row
    proof={'mode':'real production UI and live source; no synthetic source fallback','job_id':job_id,'ui':ui,'old_jobs_preserved':len(before['jobs']),'old_leads_preserved':len(before['leads']),'snapshots':snapshots,'job':job}
    PROOF.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'event':'verified_final','job_id':job_id,'status':job['status'],'reason':job['summary'].get('reason'),'reviewed':job['progress'].get('reviewed'),'collection':job['summary'].get('collection'),'errors':job['errors'],'results':[{'key':r['key'],'name':r['name'],'rating':r['rating'],'reviews':r['reviews'],'phones':len(r['phones']),'emails':len(r['emails']),'preparation_status':r['preparation_status'],'registration_statuses':[{'provider':c['provider'],'status':c['status'],'reason':c.get('reason')} for c in r.get('registration_checks',[])]} for r in job['results']],'old_jobs_preserved':len(before['jobs']),'old_leads_preserved':len(before['leads'])},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
