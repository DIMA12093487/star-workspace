"""Foreground client for existing-server preparation; dry run unless --execute.

Never opens live SQLite or a browser/profile. Parent must snapshot workspace DBs
and publish/restart server first. Snapshot JSON must be an exact GET job body.
"""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request,urlopen,build_opener,ProxyHandler

TARGET='33b4af46ea10453985d64067a6a0380f'

def fingerprint(job):
    return hashlib.sha256(json.dumps({'job':job,'checkpoint':None},sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()

def run(base,snapshot,*,execute=False,retry_unavailable=False,request=None):
    parsed=urlsplit(base)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.path not in ('','/') or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('Only local existing application HTTP origin allowed')
    base=base.rstrip('/')
    if request is None:
        opener=build_opener(ProxyHandler({}))
        def request(path,payload=None):
            data=None if payload is None else json.dumps(payload).encode('utf8')
            req=Request(base+path,data=data,headers={'Content-Type':'application/json','Origin':base,'X-Repustar-Request':'1'})
            with opener.open(req,timeout=900) as response:return json.load(response)
    saved=json.loads(Path(snapshot).read_text(encoding='utf-8-sig'))
    if saved.get('id')!=TARGET or saved.get('kind','maps')!='maps' or len(saved.get('results',[]))!=10:raise ValueError('Snapshot must identify exactly the authorized current ten')
    path='/api/jobs/'+TARGET
    current=request(path)
    if fingerprint(current)!=fingerprint(saved):raise ValueError('Live job differs from supplied snapshot; do not overwrite')
    keys=[r['key'] for r in saved['results']]
    if len(set(keys))!=10:raise ValueError('Ten unique identities required')
    payload=dict(expected_keys=keys,expected_sha256=fingerprint(current),retry_unavailable=retry_unavailable)
    if not execute:return dict(dry_run=True,job_id=TARGET,companies=10,endpoint=path+'/prepare-contacts',payload=payload)
    result=request(path+'/prepare-contacts',payload)
    after=request(path)
    if [r['key'] for r in after['results']]!=keys or after['settings']!=saved['settings'] or after['progress']!=saved['progress'] or after['errors']!=saved['errors']:
        raise RuntimeError('Repair readback failed invariants; inspect snapshot before doing anything else')
    if after.get('contact_recovery')!=result.get('contact_recovery'):raise RuntimeError('Recovery receipt mismatch')
    return dict(job_id=TARGET,status=after['status'],contact_recovery=after['contact_recovery'],source_states=[dict(key=r['key'],state=r.get('contact_preparation')) for r in after['results']])

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',default='http://127.0.0.1:8766')
    parser.add_argument('--snapshot',required=True,help='Exact public GET /api/jobs/<current-job-id> JSON; no envelope')
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--retry-unavailable',action='store_true',help='Explicit bounded retry of previous unsuccessful sources only')
    args=parser.parse_args()
    print(json.dumps(run(args.base,args.snapshot,execute=args.execute,retry_unavailable=args.retry_unavailable),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
