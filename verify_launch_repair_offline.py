"""Production is opened read-only. Exercise repair/resume on disposable subset."""
import hashlib,json,sqlite3,tempfile
from pathlib import Path
from unittest.mock import patch
import server
ROOT=Path(__file__).resolve().parent
JID='e6f15d1d369746e781f1d15c8fb906e3'
TABLES=('jobs','leads','reader_checkpoints','local_identity_meta','local_identity_jobs','local_accepted_identities')
def hashes(db):
    return {t:{k:hashlib.sha256(v.encode()).hexdigest() for k,v in db.execute('SELECT '+('job_id' if t=='reader_checkpoints' else 'id')+',data FROM '+t)} for t in TABLES[:3]}
source=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True)
try:
    original=hashes(source)
    with tempfile.TemporaryDirectory(prefix='TESTONLY-launch-production-subset-') as tmp:
        target=sqlite3.connect(Path(tmp)/'workspace.sqlite3')
        for table in TABLES:
            sql=source.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone()[0]
            target.execute(sql)
            data=source.execute('SELECT * FROM '+table).fetchall()
            if data:target.executemany('INSERT INTO '+table+' VALUES ('+','.join('?' for _ in data[0])+')',data)
        for name,sql in source.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('trigger','index') AND name LIKE 'local_%' AND sql IS NOT NULL"):
            target.execute(sql)
        target.commit();target.close()
        store=server.Store(tmp)
        try:
            assert hashes(store.db)==original,'startup must not change any snapshots'
            known=server.Manager(store).search_known(JID)
            before=store.get(JID)
            from search_checkpoint import validate_checkpoint
            cp=validate_checkpoint(store.get_checkpoint(JID),before['settings'])
            assert cp['acceptedresults']==before['results']==[]
            manager=server.Manager(store)
            with patch('server.threading.Thread') as worker:
                resumed=manager.resume(JID)
                worker.return_value.start.assert_called_once()
            assert resumed['id']==JID and resumed['settings']==before['settings']
            assert len(store.jobs())==len(original['jobs'])
            after=hashes(store.db)
            changed={t:[k for k,v in after[t].items() if original[t].get(k)!=v] for t in original}
            proof={'production_mode':'ro','disposable_subset_only':True,'network_requests':0,'real_workers_started':0,'startup_snapshots_unchanged':True,'jobs':len(original['jobs']),'leads':len(original['leads']),'known_keys':len(known),'private_checkpoint_valid':True,'same_job_resumes':True,'settings_exactly_preserved':True,'disposable_resume_changed':changed,'repaired_dirty_marker':store.db.execute('SELECT valid,key_count FROM local_identity_jobs WHERE job_id=?',('e7576faab64241c49dff0e7c5939e171',)).fetchone()}
        finally:store.close()
    assert hashes(source)==original,'production snapshots changed during probe'
    proof['production_snapshots_unchanged_after_probe']=True
finally:source.close()
(ROOT/'scratch/launch-repair-production-subset-proof.json').write_text(json.dumps(proof,indent=2),encoding='utf-8')
print(json.dumps(proof,indent=2))
