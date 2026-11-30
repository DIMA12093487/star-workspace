"""Replay actual captured Ddcar data against prior jobs; never write production."""
import hashlib,json,sqlite3,tempfile,threading
from pathlib import Path
import server,maps_reader as m
ROOT=Path(__file__).resolve().parent
SCRATCH=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def production():
 with sqlite3.connect('file:'+(ROOT/'.runtime/workspace.sqlite3').as_posix()+'?mode=ro',uri=True) as db:
  return {t:{k:json.loads(v) for k,v in db.execute('SELECT id,data FROM '+t)} for t in ('jobs','leads')}
before=production();ordered=sorted(before['jobs'].values(),key=lambda j:j['created_at'],reverse=True)
occurrences=[(j,r) for j in ordered for r in j['results'] if 'ddcar' in r.get('name','').lower().replace(' ','')]
assert len(occurrences)>=2
latest,company=occurrences[0];older=[(j,r) for j,r in occurrences[1:] if j['created_at']<latest['created_at']]
assert older,'need previous accepted company, not a within-run duplicate'
source=None
for f in sorted((ROOT/'.runtime/evidence'/latest['id']).glob('*.html')):
 text=f.read_text(encoding='utf-8',errors='replace')
 try:rows=m.parse_businesses(text,include_promoted=True)
 except m.p.Unavailable:continue
 if any('org:'+r['id']==company['key'] for r in rows):source=(f,text);break
assert source,'actual raw evidence of duplicated organization required'
with tempfile.TemporaryDirectory(prefix='history-dedup-replay-',dir=SCRATCH) as tmp:
 store=server.Store(Path(tmp));manager=server.Manager(store)
 try:
  with store.db:
   for j in ordered:
    if j['created_at']<latest['created_at']:store._save(j)
  settings=latest['settings']|{'until_target':False}
  current=store.create({'kind':'maps','settings':settings});known=manager.search_known(current['id'])
  assert m.p.is_known(company,known)
  assert not company.get('chain_id') or 'chain:'+str(company['chain_id']) in known
  reader=manager.reader_factory(store.path/'evidence'/current['id']);calls=[]
  def fetch(url):
   calls.append(url)
   if len(calls)==1:return source[1]
   raise m.p.Unavailable('Only the first real captured page is replayed; no external I/O')
  reader.fetch=fetch;reader.sheets=lambda:set()
  result=reader.run(current['settings'],lambda c:store.update(current['id'],c),threading.Event())
  assert all(r['key']!=company['key'] and (not company.get('chain_id') or r.get('chain_id')!=company['chain_id']) for r in result['results'])
  assert any(r['key']==company['key'] and r['reason']=='already_known' for r in result['summary']['rejected_samples'])
  proof={'verified':True,'mode':'offline replay of real captured HTTP, no external I/O','name':company['name'],'key':company['key'],'chain_id':company.get('chain_id'),'prior_job':older[0][0]['id'],'duplicate_job':latest['id'],'captured_html':str(source[0]),'dedup_uses_unimported_previous_results':True,'dedup_rejection':'already_known','prior_production_jobs':len(before['jobs']),'prior_production_leads':len(before['leads']),'reader_status':result['status']}
 finally:manager.close();store.close()
after=production();assert digest(after)==digest(before),'production must remain byte-for-byte semantically unchanged'
proof['production_preserved']=True
(SCRATCH/'history-dedup-replay-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(proof,ensure_ascii=False))
