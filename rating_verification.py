"""Exact-identity public Maps SSR metrics; sparse zero triples are not proof."""
import copy
import math


def needs_verification(row):
    rating=row.get('rating')
    return (type(rating) not in (int,float) or not math.isfinite(rating)
            or not 0<rating<=5 or type(row.get('reviews')) is not int
            or row['reviews']<0)


def detail_metrics(objects, org_id):
    """Only ratingData attached to the selected exact org ID, never schema/cards.

    Prefer complete positive metrics over placeholders. Conflicting positive
    observations fail closed, independently of their order in the document.
    No currently observed SSR zero marker proves a genuinely unrated business.
    """
    positives={}
    for obj in objects:
        ids=[str(obj[k]) for k in ('id','businessId') if obj.get(k) is not None]
        if not ids or any(value!=str(org_id) for value in ids): continue
        rd=obj.get('ratingData')
        if not isinstance(rd,dict): continue
        rating=rd.get('ratingValue'); reviews=rd.get('reviewCount')
        if (type(rating) not in (int,float) or not math.isfinite(rating)
                or not 0<rating<=5 or type(reviews) is not int or reviews<0): continue
        # Keep complete raw data, picking duplicates deterministically.
        import json
        key=(rating,reviews)
        previous=positives.get(key)
        if previous is None or json.dumps(rd,sort_keys=True)<json.dumps(previous,sort_keys=True):
            positives[key]=copy.deepcopy(rd)
    if len(positives)!=1:
        return dict(rating=None,reviews=None,status='conflict' if positives else 'unverified',ratingData=None)
    (rating,reviews), raw=next(iter(positives.items()))
    return dict(rating=rating,reviews=reviews,status='verified',ratingData=raw)
