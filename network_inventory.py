"""Pure, provenance-scoped branch inventory. Never changes a lead's identity/metrics.

apply_inventory(record, branches, proof=None, settings=None) mutates only inventory
fields, merges existing evidence, and returns record. Inputs are branch evidence
(org_id, chain_id, address, status, rating, reviews, source_url, checked_at).
No network, database, guessed URLs or completeness inference is performed here.
"""
import copy
import json
from network_counts import _norm, apply_count_evidence
from moscow_scope import is_in_scope
from rating_verification import needs_verification


def qualified(branch, settings=None):
    """Business point filters only; optional contacts never exclude a branch."""
    s=settings or {}
    if needs_verification(branch): return False
    rating=branch['rating']; reviews=branch['reviews']
    if s.get('rating_enabled',True) and not s.get('rating_min',0)<=rating<=s.get('rating_max',5): return False
    if s.get('reviews_enabled',True):
        if reviews<s.get('reviews_min',0): return False
        if s.get('reviews_max_enabled',False) and reviews>s.get('reviews_max',20): return False
    if s.get('site_enabled',False):
        present=bool(branch.get('site_present',branch.get('site')))
        if s.get('site_mode')=='with' and not present: return False
        if s.get('site_mode')=='without' and present: return False
    return True


def branch_order(branch):
    return (branch['rating'] if not needs_verification(branch) else float('inf'),
            -(branch.get('reviews') or 0), str(branch.get('org_id','')))


def lead_branch(record):
    """Accepted exact SSR identity, retaining the observation's timestamp."""
    import re
    from urllib.parse import urlparse
    def oid(url):
        if not isinstance(url,str): return None
        u=urlparse(url)
        if u.scheme!='https' or u.hostname not in ('yandex.ru','yandex.com') or u.username or u.password: return None
        m=re.fullmatch(r'/maps/org/(?:[^/]+/)?([0-9]+)/?',u.path)
        return m[1] if m else None
    key=re.fullmatch(r'org:([0-9]+)',str(record.get('key','')))
    if not key or oid(record.get('maps_url'))!=key[1] or needs_verification(record): return None
    if record.get('org_id') is not None and str(record['org_id'])!=key[1]: return None
    if not isinstance(record.get('address'),str) or not record['address'].strip(): return None
    if record.get('status','open') not in ('open','operating'): return None
    identity=[e for e in record.get('evidence',[]) if e.get('kind')=='org_identity_from_ssr']
    if not identity or any(oid(e.get('url'))!=key[1] for e in identity): return None
    sourced=[e for e in identity if e.get('checked_at')]
    if not sourced: return None
    e=min(sourced,key=lambda v:str(v['checked_at']))
    return dict(org_id=key[1],chain_id=record.get('chain_id'),address=record['address'],
                maps_url=record['maps_url'],source_url=e['url'],checked_at=e['checked_at'],
                status='open',rating=record['rating'],reviews=record['reviews'],
                site_present=record.get('site_present',bool(record.get('site'))))


def apply_inventory(record, branches, proof=None, settings=None):
    """Merge all observed active physical branches and ordered qualified points.

    Exact proof is optional; see network_counts.count_evidence's strict schema.
    Caller must supply actual source timestamps, never the refresh timestamp.
    Multiple snapshots retain their original per-source metrics in observations.
    """
    rows=copy.deepcopy(record.get('branch_evidence',[]))+copy.deepcopy(list(branches))
    selected=lead_branch(record)
    if selected: rows.append(selected)
    expanded=(settings or {}).get('include_moscow_region',record.get('branch_scope')=='moscow_region')
    eligible=[]
    for b in rows:
        if not isinstance(b,dict): continue
        if str(b.get('chain_id',''))!=str(record.get('chain_id')): continue
        if not is_in_scope(b.get('address'),record['city'],expanded): continue
        if b.get('status') not in ('open','operating'): continue
        if not b.get('source_url') or not b.get('checked_at') or not str(b.get('org_id','')).isdigit(): continue
        eligible.append(b)
    # Connected components on both identifiers AND physical addresses prevent
    # duplicate snapshots/duplicate IDs from inflating the observed minimum.
    groups=[]
    for b in eligible:
        hits=[g for g in groups if any(v['org_id']==b['org_id'] or _norm(v['address'])==_norm(b['address']) for v in g)]
        combined=[b]
        for g in hits: groups.remove(g); combined.extend(g)
        groups.append(combined)
    inventory=[]
    for group in groups:
        snapshots={}
        for b in group:
            for item in b.get('observations',[{k:v for k,v in b.items() if k!='observations'}]):
                snapshots[json.dumps(item,sort_keys=True,ensure_ascii=False)]=item
        values=list(snapshots.values())
        # Latest valid metrics win; placeholders cannot erase verified values.
        values.sort(key=lambda v:(not needs_verification(v),str(v['checked_at']),json.dumps(v,sort_keys=True)),reverse=True)
        selected=copy.deepcopy(values[0]); selected['observations']=sorted(values,key=lambda v:(str(v['checked_at']),v['source_url']))
        inventory.append(selected)
    record['branch_evidence']=sorted(inventory,key=branch_order)
    record['problem_points']=[copy.deepcopy(v) for v in record['branch_evidence'] if qualified(v,settings)]
    record['weakest_branch']=copy.deepcopy(record['problem_points'][0]) if record['problem_points'] else None
    if proof is not None: record['network_exact_proof']=copy.deepcopy(proof)
    apply_count_evidence(record,settings=settings)
    return record
