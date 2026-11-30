"""Bounded saved-card reads, never company discovery or account access."""
from copy import deepcopy
import math
import re
from urllib.parse import urlsplit
import maps_reader as m

SCALAR_FIELDS=('exact_city_count','rating','reviews','site','site_present','branches_total','branches_min','branches_exact','branch_scope','branches_display','branch_scope_caption','rating_mean','rating_mean_count','rating_mean_scope')
DEPENDENT_FIELDS=('site_candidates','branch_evidence','network_count_evidence')
COUNT_FIELDS=('branches_total','exact_city_count','branches_min','branches_exact','branch_scope','branches_display','branch_scope_caption','rating_mean','rating_mean_count','rating_mean_scope','branch_evidence','network_count_evidence')


def project(target, patch):
    from social_contact_overlay import _field_locked
    for field in SCALAR_FIELDS+DEPENDENT_FIELDS:
        if field not in patch or _field_locked(target,field):continue
        if field in COUNT_FIELDS and any(_field_locked(target,f) for f in COUNT_FIELDS):continue
        if field in ('branch_evidence','network_count_evidence','rating_mean','rating_mean_count','rating_mean_scope') and any(_field_locked(target,f) for f in ('rating','reviews')):continue
        if field in ('site','site_present','site_candidates') and any(_field_locked(target,f) for f in ('site','websites')):continue
        value=patch[field]
        if field=='rating' and (type(value) not in (int,float) or not math.isfinite(value) or not 0<value<=5):continue
        if field=='reviews' and (type(value) is not int or value<0):continue
        target[field]=deepcopy(value)


def refresh(row, kind, fetch):
    """Return explicit diagnostics. Missing fields never erase saved facts."""
    from social_contact_overlay import _append, _field_locked
    from contact_preparation import official_site_candidates
    source={'google':'google_maps','2gis':'dgis','yandex':'maps'}.get(row.get('source'),row.get('source'))
    if source and source!=kind:return dict(status='unavailable',reason='source_identity_mismatch',fields=[])
    url=row.get('maps_url'); key=row.get('key','')
    if not m.safe_link(url):return dict(status='unavailable',reason='saved_source_url_missing',fields=[])
    u=urlsplit(url)
    raw=None
    if kind=='maps':
        ident=key[4:] if re.fullmatch(r'org:\d+',key) else None
        if not ident or u.hostname not in ('yandex.ru','yandex.com') or not re.fullmatch(r'/maps/org/(?:[^/]+/)?'+ident+r'/?',u.path):
            return dict(status='unavailable',reason='source_identity_mismatch',fields=[])
        text=fetch(url);m.p.assert_page(text)
        objects=list(m.ssr_objects(text))
        exact=[v for v in objects if str(v.get('id',v.get('businessId','')))==ident and not any(str(v[k])!=ident for k in ('id','businessId') if k in v) and 'fullAddress' in v]
        if not exact:return dict(status='unavailable',reason='exact_card_absent',fields=[])
        metrics=m.detail_metrics(objects,ident)
        raw=exact[0]
        parsed=next((v for v in m.parse_businesses(text,include_promoted=True) if str(v.get('id'))==ident),None)
        if parsed:
            contacts={'phones':sorted({v for d in parsed.get('phones',[]) if isinstance(d,dict) for v in [m.p.phone(d.get('number',''))] if v})}
            for value in parsed.get('urls',[]):
                link=value.get('url') if isinstance(value,dict) else value
                link=m.social_link(link) if isinstance(link,str) else None
                if not link:continue
                for family,hosts in (('telegram',('t.me','telegram.me')),('vk',('vk.com','vk.ru')),('whatsapp',('wa.me','api.whatsapp.com','whatsapp.com'))):
                    if m.p.domain(link) in hosts and m.valid_public_channel(link,family):contacts.setdefault(family,[]).append(link)
            _append(row,contacts)
        fresh={k:metrics[k] for k in ('rating','reviews') if metrics[k] is not None}
        candidates=official_site_candidates(dict(site=raw.get('url'),urls=raw.get('urls',[])),url)
        if candidates:fresh.update(site=candidates[0]['url'],site_present=True,site_candidates=candidates)
    elif kind in ('dgis','google_maps'):
        from bs4 import BeautifulSoup
        if kind=='dgis':
            import dgis_reader as provider
            seed=provider.firm(url)
            if not seed or seed['key']!=key:return dict(status='unavailable',reason='source_identity_mismatch',fields=[])
        else:
            import google_maps_reader as provider
            from urllib.parse import parse_qs
            cid=parse_qs(u.query).get('cid',[None])[0]
            fid=re.search(r'!1s(0x[0-9a-f]+:0x[0-9a-f]+)',url,re.I)
            observed=str(int(fid[1].split(':')[1],16)) if fid else cid
            if u.hostname not in ('www.google.com','google.com','maps.google.com') or not observed or key!='google:'+observed:
                return dict(status='unavailable',reason='source_identity_mismatch',fields=[])
            seed=dict(row)
        text=fetch(url);m.p.assert_page(text)
        if kind=='google_maps':
            canonical=BeautifulSoup(text,'html.parser').select_one('link[rel="canonical"][href]')
            if not canonical or canonical['href']!=url:return dict(status='unavailable',reason='exact_card_absent',fields=[])
        detail=provider.parse_detail(text,seed)
        fresh={k:detail[k] for k in ('rating','reviews') if detail.get(k) is not None}
        if kind=='dgis' and type(detail.get('branches_total')) is int and detail['branches_total']>0:
            fresh['branches_total']=detail['branches_total']
        if detail.get('site'):
            fresh.update(site=detail['site'],site_present=True,site_candidates=[dict(url=detail['site'],source_url=url,kind='explicit_maps_website')])
        _append(row,{k:detail[k] for k in ('phones','emails','telegram','vk','whatsapp') if k in detail})
    else:
        return dict(status='unavailable',reason='provider_not_supported',fields=[])
    project(row,fresh)
    # Metrics in the selected physical point must agree with the main card.
    for branch in ([] if _field_locked(row,'branch_evidence') else row.get('branch_evidence',[])):
        if str(branch.get('org_id',''))==key.removeprefix('org:') or branch.get('maps_url')==url:
            branch.update({k:row[k] for k in ('rating','reviews') if k in fresh})
    branch_updated=False
    chain=raw.get('chain') if isinstance(raw,dict) else None
    chain=chain if isinstance(chain,dict) else {}
    chain_id=str(row.get('chain_id') or '')
    chain_url=chain.get('url')
    city=row.get('city')
    if chain_url and m.safe_link(chain_url) and city and chain_id and str(chain.get('id'))==chain_id and not any(_field_locked(row,f) for f in COUNT_FIELDS+('rating','reviews')):
        cu=urlsplit(chain_url)
        if cu.hostname in ('yandex.ru','yandex.com') and re.fullmatch(r'/maps/chain/(?:[^/]+/)?'+re.escape(chain_id)+r'/?',cu.path):
            try:
                rows=m.parse_businesses(fetch(chain_url),include_promoted=True)
                verified=m.scoped_network(rows,chain_id,city,row.get('branch_scope')=='moscow_region')
                if verified:
                    from network_counts import apply_count_evidence
                    row['branch_evidence']=[dict(org_id=v['id'],chain_id=chain_id,address=v['address'],maps_url=m.p.maps_url(v),source_url=chain_url,checked_at=m.p.stamp(),status=v['status'],rating=v.get('rating'),reviews=v.get('reviews')) for v in verified]
                    for point in row['branch_evidence']:
                        if str(point['org_id'])==key.removeprefix('org:'):
                            point.update({f:row[f] for f in ('rating','reviews') if f in fresh})
                    proof=row.pop('network_exact_proof',None)
                    apply_count_evidence(row)
                    row['exact_city_count']=None
                    if proof is not None:row['network_exact_proof']=proof
                    branch_updated=True
            except (m.p.Unavailable,m.p.Blocked,OSError,ValueError):pass
    metric_branches=0
    if kind=='maps':
        from yandex_branch_metrics import refresh_missing_branch_metrics
        metric_branches=refresh_missing_branch_metrics(row,fetch)
    return dict(status='partial',reason='branch_minimum_observed' if branch_updated else 'branch_count_unavailable',fields=list(fresh)+(['branches_min'] if branch_updated else [])+(['branch_evidence'] if metric_branches else []))
