"""Read missing metrics of already identified Yandex physical points only."""
import math
import re
from urllib.parse import urlsplit


def refresh_missing_branch_metrics(row, fetch, check=None):
    import maps_reader as m
    from social_contact_overlay import _field_locked
    from selected_card_refresh import COUNT_FIELDS
    if any(_field_locked(row,f) for f in COUNT_FIELDS+('rating','reviews')):
        return 0
    chain=str(row.get('chain_id') or '')
    if not re.fullmatch(r'[0-9]+',chain):return 0
    source=row.get('source','maps')
    if source not in ('maps','yandex'):return 0
    cache={}; changed=0
    for point in row.get('branch_evidence',[]):
        if not isinstance(point,dict):continue
        rating=point.get('rating'); reviews=point.get('reviews')
        if type(rating) in (int,float) and math.isfinite(rating) and 0<rating<=5 and type(reviews) is int and reviews>=0:continue
        oid=str(point.get('org_id') or ''); url=point.get('maps_url')
        if str(point.get('chain_id') or '')!=chain or not re.fullmatch(r'[0-9]+',oid) or not point.get('address') or not m.safe_link(url):continue
        u=urlsplit(url)
        if u.hostname not in ('yandex.ru','yandex.com') or not re.fullmatch(r'/maps/org/(?:[^/]+/)?'+oid+r'/?',u.path):continue
        if check:check()
        if oid not in cache:
            try:
                text=fetch(url);m.p.assert_page(text)
                objects=list(m.ssr_objects(text))
                exact=[v for v in objects if str(v.get('id',v.get('businessId','')))==oid and not any(str(v[k])!=oid for k in ('id','businessId') if k in v and v[k] is not None) and v.get('fullAddress')]
                if not exact or any(isinstance(v.get('chain'),dict) and str(v['chain'].get('id',''))!=chain for v in exact):
                    cache[oid]=None
                else:cache[oid]=m.detail_metrics(objects,oid)
            except m.p.Blocked:raise
            except (m.p.Unavailable,OSError,ValueError):cache[oid]=None
        if check:check()
        metrics=cache[oid]
        if not metrics or metrics.get('status')=='conflict':continue
        patch={}
        if metrics.get('status')=='verified':patch['rating']=metrics['rating']
        if type(metrics.get('reviews')) is int and metrics['reviews']>=0:patch['reviews']=metrics['reviews']
        if not patch:continue
        changed+=int(any(point.get(k)!=v for k,v in patch.items()))
        point.update(patch,metrics_source_url=url,metrics_checked_at=m.p.stamp(),metrics_verification=metrics['status'])
    return changed
