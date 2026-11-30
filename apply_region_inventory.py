"""Apply only sourced inventory fields to the saved ten, with strict rollback baseline.
No source requests, contacts, identities, historical jobs or search settings change.
"""
import copy,hashlib,json,sqlite3
from pathlib import Path
from network_inventory import apply_inventory
ROOT=Path(__file__).resolve().parent
JOB='e7576faab64241c49dff0e7c5939e171'
FIELDS=set('branch_evidence problem_points weakest_branch network_exact_proof network_count_evidence branches_min branches_exact branch_scope branch_scope_caption branches_display rating_mean rating_mean_count rating_mean_scope'.split())
def main():
    baseline=json.loads((ROOT/'scratch/polished-workspace-before.json').read_text(encoding='utf-8'))
    assert Path(baseline['backup'],'workspace.sqlite3').is_file()
    staged=json.loads((ROOT/'scratch/region-inventory-observations.json').read_text(encoding='utf-8'))
    assert staged['job_id']==JOB
    db=sqlite3.connect(ROOT/'.runtime/workspace.sqlite3',timeout=5)
    try:
        db.execute('BEGIN IMMEDIATE')
        raw=db.execute('SELECT data FROM jobs WHERE id=?',(JOB,)).fetchone()[0]
        assert hashlib.sha256(raw.encode()).hexdigest()==baseline['hashes']['jobs'][JOB],'Saved job changed after backup'
        job=json.loads(raw);original=copy.deepcopy(job);assert job['status']=='completed' and len(job['results'])==10
        assert not any(json.loads(s)['status'] in ('running','stopping') for s, in db.execute('SELECT data FROM jobs'))
        summary=[]
        for row in job['results']:
            old=copy.deepcopy(row)
            apply_inventory(row,staged['chains'].get(str(row.get('chain_id')),[]),settings=job['settings']|{'include_moscow_region':True})
            assert {k:v for k,v in row.items() if k not in FIELDS}=={k:v for k,v in old.items() if k not in FIELDS},'Only inventory may change'
            summary.append({'name':row['name'],'before':old.get('branches_min'),'found':row['branches_min'],'weak_points':len(row['problem_points']),'scope':row['branch_scope']})
        assert {k:v for k,v in job.items() if k!='results'}=={k:v for k,v in original.items() if k!='results'}
        assert [r['key'] for r in job['results']]==[r['key'] for r in original['results']]
        db.execute('UPDATE jobs SET data=? WHERE id=?',(json.dumps(job,ensure_ascii=False,allow_nan=False),JOB));db.commit()
        saved=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(JOB,)).fetchone()[0]);assert saved==job
        after={t:{key:hashlib.sha256(value.encode()).hexdigest() for key,value in db.execute('SELECT '+('job_id' if t=='reader_checkpoints' else 'id')+',data FROM '+t)} for t in baseline['hashes']}
        changed={t:[key for key,v in values.items() if baseline['hashes'][t].get(key)!=v] for t,values in after.items()}
        assert changed=={'jobs':[JOB],'leads':[],'reader_checkpoints':[]}
        proof={'verified':True,'rows':summary,'fresh_requests':0,'contacts_and_identity_unchanged':True,'settings_unchanged':True,'other_jobs_unchanged':len(after['jobs'])-1,'leads_unchanged':len(after['leads']),'checkpoints_unchanged':len(after['reader_checkpoints'])}
        (ROOT/'scratch/polished-inventory-applied-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(proof,ensure_ascii=False))
    except BaseException:
        db.rollback();raise
    finally:db.close()
if __name__=='__main__':main()
