"""Stage actual branch observations from saved captures only; never writes jobs."""
import json,sqlite3
from pathlib import Path
from urllib.parse import urlsplit
import maps_reader as maps
ROOT=Path(__file__).resolve().parent
JOB='e7576faab64241c49dff0e7c5939e171'
def main():
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True)
    job=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(JOB,)).fetchone()[0]);db.close()
    chains={str(r['chain_id']):r['name'] for r in job['results'] if r.get('chain_id')}
    records={chain:[] for chain in chains};seen=set();pages=0
    for path in sorted((ROOT/'.runtime/evidence'/JOB).glob('*.json')):
        meta=json.loads(path.read_text(encoding='utf-8'));url=meta.get('url','');u=urlsplit(url);html=path.with_suffix('.html')
        if u.hostname not in ('yandex.ru','yandex.com') or not u.path.startswith('/maps/') or not html.is_file() or meta.get('http_status')!=200 or not meta.get('checked_at'):continue
        rows=maps.parse_businesses(html.read_text(encoding='utf-8'),include_promoted=True);pages+=1
        for r in rows:
            chain=str((r.get('chain') or {}).get('id',''));identity=(url,str(r.get('id')),meta['checked_at'])
            if chain not in records or identity in seen:continue
            seen.add(identity)
            records[chain].append({'org_id':str(r['id']),'chain_id':chain,'address':r['address'],'maps_url':maps.p.maps_url(r),'status':r['status'],'rating':r.get('rating'),'reviews':r.get('reviews'),'source_url':url,'checked_at':meta['checked_at'],'promoted':r.get('promoted',False)})
    output={'job_id':JOB,'source':'existing_public_maps_captures','source_pages':pages,'chains':records}
    target=ROOT/'scratch/region-inventory-observations.json';target.write_text(json.dumps(output,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'file':str(target),'source_pages':pages,'chains':{chains[k]:{'observations':len(v),'unique_org_ids':len({b['org_id'] for b in v})} for k,v in records.items()},'fresh_requests':0},ensure_ascii=False))
if __name__=='__main__':main()
