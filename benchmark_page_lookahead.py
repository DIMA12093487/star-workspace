"""Strict real-capture comparison; no network, no synthetic unavailable bodies."""
import hashlib,importlib.util,json,pathlib,socket,sqlite3,subprocess,threading,time
from unittest.mock import patch
import maps_reader as after
ROOT=pathlib.Path(__file__).resolve().parent
BACKUP=ROOT/'backups/page-lookahead-1792971882847384600/maps_reader.py'
spec=importlib.util.spec_from_file_location('lookahead_before',BACKUP);before=importlib.util.module_from_spec(spec);spec.loader.exec_module(before)
JID='6436e0ccbdce486e8fce1de9a5fd5a4d'
db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True)
settings=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(JID,)).fetchone()[0])['settings'];db.close()
known=set(json.loads((ROOT/'scratch/measured-speed-known.json').read_text(encoding='utf-8'))['keys'])
metadata={};conflicts=[]
folders=[ROOT/'.runtime/evidence'/JID,ROOT/'scratch/observed-pages-1792971757867399000',ROOT/'scratch/live-speed-lookahead-1792972101543070700/evidence']
for folder in folders:
    for file in folder.glob('*.json'):
        meta=json.loads(file.read_text(encoding='utf-8'))
        if not isinstance(meta,dict) or 'url' not in meta or not file.with_suffix('.html').exists():continue
        if meta['url'] in metadata:
            conflicts.append(meta['url']);continue
        metadata[meta['url']]=(meta,file.with_suffix('.html'))
class CoverageStop(BaseException):pass
class PrefixStop(BaseException):pass
def forbidden(*a,**k):raise AssertionError('Network forbidden in replay')
def run(module,stop_first):
    calls=[];last={};first=None;missing=None;contact_attempts=[];start=time.perf_counter();max_ingested=0
    def fetch(url):
        nonlocal missing
        if module.p.domain(url)!='yandex.ru':contact_attempts.append(dict(url=url,preceding_requests=len(calls)))
        if url not in metadata:missing=url;raise CoverageStop(url)
        meta,file=metadata[url];calls.append(url)
        if meta.get('http_status')!=200 or meta.get('curl_exit')!=0:raise module.p.Unavailable('Recorded transport failure '+url)
        return file.read_text(encoding='utf-8',errors='replace')
    def emit(v):
        nonlocal first,max_ingested
        last.clear();last.update(v);max_ingested=max(max_ingested,v['progress']['candidates'])
        if v['results'] and first is None:
            first=dict(request_count=len(calls),key=v['results'][0]['key'],name=v['results'][0]['name'],rating=v['results'][0]['rating'],reviewed=v['progress']['reviewed'])
            if stop_first:raise PrefixStop()
    try:out=module.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:known.copy()).run(settings,emit,threading.Event())
    except (CoverageStop,PrefixStop):out=last
    return dict(contact_attempts=contact_attempts,calls=calls,request_count=len(calls),first_eligible=first,missing_url=missing,cpu_wall_seconds=time.perf_counter()-start,discovered=max_ingested,reviewed=out['progress']['reviewed'],accepted=len(out['results']),prepared=sum(r.get('preparation_status')=='ready' for r in out['results']))
proof=dict(settings=settings,known_sha256=hashlib.sha256(json.dumps(sorted(known)).encode()).hexdigest(),capture_folders=[str(p) for p in folders],capture_count=len(metadata),duplicate_capture_urls=conflicts,scope='Real bodies, same settings/frozen historical known; strict captured-prefix, not live wall speed')
with patch.object(socket,'socket',forbidden),patch.object(socket,'getaddrinfo',forbidden),patch.object(subprocess,'run',forbidden):
    for name,module in [('before',before),('after',after)]:proof[name]=dict(prefix=run(module,True),coverage=run(module,False))
path=ROOT/'scratch/page-lookahead-comparison.json';path.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(proof,ensure_ascii=True,indent=2));print(path)
