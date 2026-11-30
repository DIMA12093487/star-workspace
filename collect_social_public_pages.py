"""Finite resumable public reads for existing saved social destinations.

Run manually in foreground. No daemon, schedule, account access or sends.
"""
import argparse,asyncio,json,sqlite3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from social_saved_inventory import saved_inventory
from public_social_fetch import PublicPageCache,fetch_vk_pages,scoped_public_html

def main():
    p=argparse.ArgumentParser();p.add_argument('--data-dir',required=True);p.add_argument('--cache-db',required=True);p.add_argument('--family',choices=('vk','telegram','all'),default='all');p.add_argument('--batch-size',type=int,default=45);a=p.parse_args()
    inventory=saved_inventory(Path(a.data_dir).resolve());cache=PublicPageCache(a.cache_db)
    urls=inventory['urls'];pending=[u for u in urls if cache.get(u) is None and (a.family=='all' or (('t.me/' in u)==(a.family=='telegram')))]
    batch=pending[:max(0,a.batch_size)];tg=[u for u in batch if 't.me/' in u];vk=[u for u in batch if 'vk.' in u]
    count=0
    def progress(url,result):
        nonlocal count
        count+=1;print(json.dumps({'checked':count,'batch':len(batch),'url':url,'status':result['status'],'expanded':result.get('expanded',False),'contacts_sections':result.get('contacts_sections',0)},ensure_ascii=False),flush=True)
    def telegram(url):
        from maps_reader import SafeHTTP
        try:
            html=scoped_public_html(SafeHTTP().get(url));return {'url':url,'html':html,'status':'checked' if 'tgme_' in html else 'unavailable'}
        except Exception as exc:return {'url':url,'html':'','status':'unavailable','error':type(exc).__name__}
    with ThreadPoolExecutor(max_workers=6) as pool:
        fs={pool.submit(telegram,u):u for u in tg}
        for f in as_completed(fs):
            u=fs[f];r=f.result();cache.put(u,r);progress(u,r)
    if vk:asyncio.run(fetch_vk_pages(vk,cache,concurrency=3,progress=progress))
    remaining=sum(cache.get(u) is None for u in urls)
    print(json.dumps({'total_destinations':len(urls),'processed_batch':len(batch),'remaining':remaining,'jobs':inventory['jobs'],'crm_occurrences':inventory['crm_occurrences']}),flush=True)
if __name__=='__main__':main()
