"""Continue the user's existing 6/10 job through the real UI, without new search.
No filter relaxation, outreach, import, Google write or source bypass.
"""
import hashlib,json,sqlite3,time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
JID='e7576faab64241c49dff0e7c5939e171'
CHECKPOINT=ROOT/'scratch/finish-target-live-resumed.json'
PROOF=ROOT/'scratch/finish-target-live-proof.json'
def get(path):
    with urlopen(BASE+path,timeout=30) as response:return json.load(response)
def hashes():
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    out={table:{k:hashlib.sha256(v.encode()).hexdigest() for k,v in db.execute('SELECT id,data FROM '+table)} for table in ('jobs','leads')};db.close();return out

def main():
    before=json.loads((ROOT/'scratch/finish-target-before.json').read_text(encoding='utf-8'))['hashes']
    old_proof=json.loads((ROOT/'scratch/two-phase-live-proof.json').read_text(encoding='utf-8'))
    originals={r['key']:r for r in old_proof['job']['results']};assert len(originals)==6
    old=get('/api/jobs/'+JID)
    if not CHECKPOINT.exists():
        assert old['status'] in ('partial','cancelled','interrupted'),old['status']
        assert {r['key'] for r in old['results']}==set(originals)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1050});page.set_default_timeout(120000);errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(BASE)
                button=page.get_by_role('button',name='Продолжить до цели',exact=True)
                button.wait_for()
                with page.expect_response(lambda r:r.url==BASE+'/api/jobs/'+JID+'/resume' and r.request.method=='POST') as info:button.click()
                response=info.value;resumed=response.json();assert response.status==200,resumed
                assert response.request.post_data_json=={}
                assert resumed['id']==JID and resumed['status']=='running'
                assert {r['key'] for r in resumed['results']}==set(originals)
                assert resumed['settings']['finish_target'] is True
                assert resumed['settings']['limit']==10
                for key in ('rating_enabled','rating_min','rating_max','reviews_enabled','reviews_min','reviews_max_enabled','branches_enabled','branches_min','branches_max','queries','city'):
                    assert resumed['settings'][key]==old['settings'][key],key
                assert not errors,errors
                CHECKPOINT.write_text(json.dumps({'job_id':JID,'original_results':6,'ui_resume_clicked':True,'created_new_job':False,'started_at':resumed.get('resumed_at'),'errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
                print(json.dumps({'event':'resumed_same_job','job_id':JID,'accepted':6,'target':10,'finish_target':True,'business_filters_unchanged':True}),flush=True)
            finally:browser.close()
    deadline=time.monotonic()+7200;snapshots=[];last=None
    while True:
        job=get('/api/jobs/'+JID);p=job['progress'];rows=job['results']
        assert set(originals)<={r['key'] for r in rows}
        assert len(rows)<=10 and len({r['key'] for r in rows})==len(rows)
        signature=(job['status'],p.get('stage'),len(rows),p.get('prepared'))
        if signature!=last:
            snapshot={'status':job['status'],'stage':p.get('stage'),'accepted':len(rows),'reviewed':p.get('reviewed'),'fetched':p.get('fetched'),'elapsed_seconds':p.get('elapsed_seconds'),'preparation_elapsed_seconds':p.get('preparation_elapsed_seconds')};snapshots.append(snapshot);print(json.dumps(snapshot,ensure_ascii=False),flush=True);last=signature
        if job['status'] not in ('running','stopping'):break
        if time.monotonic()>=deadline:raise RuntimeError('Observation window ended; job remains active under user control; do not recreate search')
        time.sleep(3)
    after=hashes()
    assert set(after['jobs'])==set(before['jobs']) and after['leads']==before['leads']
    assert all(after['jobs'].get(k)==v for k,v in before['jobs'].items() if k!=JID)
    for row in job['results']:
        assert 0<row['rating']<=job['settings']['rating_max']
        if row['key'] in originals:
            original=originals[row['key']]
            assert all(row[k]==original[k] for k in ('rating','reviews','address','maps_url'))
            assert set(original['phones'])<=set(row['phones'])
    proof={'mode':'live production resume; no fixtures or fallback source responses','job_id':JID,'no_new_job_created':True,'unrelated_jobs_preserved':len(before['jobs'])-1,'leads_preserved':len(before['leads']),'original_six_preserved':True,'snapshots':snapshots,'goal_reached':len(job['results'])==10,'job':job}
    PROOF.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'event':'verified_final','goal_reached':proof['goal_reached'],'job_id':JID,'status':job['status'],'reason':job['summary'].get('reason'),'progress':job['progress'],'collection':job['summary'].get('collection'),'errors':job['errors'],'results':[{'key':r['key'],'name':r['name'],'rating':r['rating'],'reviews':r['reviews'],'old':r['key'] in originals,'phones':len(r['phones']),'emails':len(r['emails']),'preparation_status':r.get('preparation_status')} for r in job['results']],'unrelated_jobs_preserved':proof['unrelated_jobs_preserved'],'leads_preserved':proof['leads_preserved']},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
