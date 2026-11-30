"""Captured-source acceptance of optional-contact two-phase collection.
No network, registration lookup, production writes or synthetic fallback pages.
"""
import json
import sqlite3
import threading
import time
from pathlib import Path
import maps_reader as m
from local_identity_index import LocalIdentityIndex
from exports import export_job
ROOT=Path(__file__).resolve().parent

def main():
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    original=json.loads(db.execute('SELECT data FROM jobs WHERE id=?',('7aa32471bada44cbbfd19291582c6c1d',)).fetchone()[0])
    known=LocalIdentityIndex(db,m.p.identity).known('two-phase-read-only-replay')
    for (raw,) in db.execute('SELECT data FROM leads'):
        row=json.loads(raw);known.update(m.p.identity(row))
        if row.get('chain_id'):known.add('chain:'+str(row['chain_id']))
    db.close()
    settings=original['settings']|dict(phone_required=False,telegram_required=False,whatsapp_required=False,email_required=False,site_enabled=False,site_mode='any',ranges_mode=True,until_target=True,smart_search=True)
    pages={}
    for directory in (ROOT/'.runtime/evidence',ROOT/'scratch/rating-direct-live'):
        for meta in directory.rglob('*.json'):
            try:data=json.loads(meta.read_text(encoding='utf-8'));html=meta.with_suffix('.html')
            except (ValueError,OSError):continue
            if data.get('http_status')!=200 or data.get('curl_exit',0)!=0 or not html.exists() or not data.get('url'):continue
            url=data['url'];stamp=data.get('checked_at','')
            if url not in pages or stamp>pages[url][0]:pages[url]=(stamp,html)
    calls=[];missing=[];snapshots=[]
    def fetch(url):
        calls.append(url)
        if url not in pages:
            missing.append(url);raise m.p.Unavailable('Captured page unavailable; live network disabled')
        return pages[url][1].read_text(encoding='utf-8',errors='replace')
    def emit(change):
        snapshots.append({'stage':change['progress']['stage'],'shortlisted':change['progress'].get('shortlisted'),'prepared':change['progress'].get('prepared'),'accepted':len(change['results']),'calls':len(calls)})
    started=time.perf_counter()
    result=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:known).run(settings,emit,threading.Event())
    keys=[r['key'] for r in result['results']]
    assert len(keys)==len(set(keys))
    assert not set(result['summary'].get('rejection_counts',{}))&{'phone_required','telegram_required','whatsapp_required','email_required'},result['summary']
    for row in result['results']:
        assert row['preparation_status'] in ('pending','ready','partial')
        assert type(row.get('rating')) in (int,float) and 0<row['rating']<=settings['rating_max']
        assert not (m.p.identity(row)&known)
    sites=[i for i,url in enumerate(calls) if m.p.domain(url)!='yandex.ru']
    maps_calls=[i for i,url in enumerate(calls) if m.p.domain(url)=='yandex.ru']
    assert not sites or not maps_calls or min(sites)>max(maps_calls),'contact request before collection finished'
    exported=json.loads(export_job(dict(id='two-phase-captured',settings=settings,**result),'json')[0])
    assert [r['key'] for r in exported['results']]==keys
    assert all('preparation_status' in r for r in exported['results'])
    proof=dict(mode='actual captured source replay; not fresh live discovery',reference_job=original['id'],settings=settings,available_captured_urls=len(pages),requested_urls=len(calls),missing_captured_urls=len(missing),elapsed_wall_seconds=round(time.perf_counter()-started,4),snapshots=snapshots,result=result)
    (ROOT/'scratch/two-phase-captured-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in proof.items() if k not in ('settings','snapshots','result')}|{'status':result['status'],'collection':result['summary'].get('collection'),'rejections':result['summary'].get('rejection_counts'),'results':[{'key':r['key'],'name':r['name'],'rating':r['rating'],'reviews':r['reviews'],'preparation_status':r['preparation_status'],'phones':len(r['phones']),'emails':len(r['emails']),'wa_public_links':len(r['whatsapp'])} for r in result['results']]},ensure_ascii=False))
if __name__=='__main__':main()
