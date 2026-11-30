"""Deterministic observed-yield scheduling, no transport or qualification policy.

All roots retain their original order. Thereafter three yield-priority requests
alternate with one oldest-first exploration request. Pagination precedes observed
street refinements as before; nothing is removed or fabricated. State is derived
solely from checkpointed reports and accepted evidence, not external priors.
"""
from collections import Counter

def prioritize_frontier(pending, discovery, accepted):
    if not pending:
        return
    roots=[i for i,item in enumerate(pending) if item[1] is None]
    if roots:
        chosen=roots[0]
    else:
        pagination=[i for i,item in enumerate(pending) if item[1].get('strategy')=='observed_pagination']
        pool=pagination or list(range(len(pending)))
        reports={r['url']:r for r in discovery if r.get('status') in ('parsed','repeated_page','unavailable')}
        extensions=sum(r.get('seed') is not None for r in reports.values())
        if extensions % 4 == 3:
            chosen=pool[0]
        else:
            pages=Counter(); novel=Counter(); observed=Counter(); yields=Counter()
            for r in reports.values():
                niche=r['query_niche']; pages[niche]+=1
                novel[niche]+=r.get('new_candidates',0); observed[niche]+=r.get('observed',0)
            for record in accepted:
                evidence=record.get('evidence',[])
                report=reports.get(evidence[0].get('url')) if evidence else None
                if report:yields[report['query_niche']]+=1
            def priority(i):
                niche=pending[i][2]
                return ((yields[niche]+0.25)/(pages[niche]+1),novel[niche]/max(1,observed[niche]),-i)
            chosen=max(pool,key=priority)
    if chosen:
        pending.insert(0,pending.pop(chosen))
