"""Conservative network counts. No I/O, no inference of completeness from links."""
import re
import math
from moscow_scope import is_in_scope


def _norm(value):
    return re.sub(r'[^\w]+', ' ', str(value).casefold().replace('ё', 'е')).strip()


def count_evidence(branches, city, chain_id, proof=None, include_moscow_region=False):
    """Count only sourced, dated, active unique addresses of this chain/city.

    Public search results cannot establish completeness, even if fewer than a
    page limit were returned. Exact and worldwide/network totals stay unknown.
    """
    scope='moscow_region' if include_moscow_region is True and _norm(city)=='москва' else 'city'
    addresses = set()
    ratings = {}
    rating_conflicts = set()
    sources = {}
    for b in branches:
        address = b.get('address', '')
        if not isinstance(address, str) or not _norm(address):
            continue
        if not is_in_scope(address,city,include_moscow_region):
            continue
        if str(b.get('chain_id', '')) != str(chain_id):
            continue
        if b.get('status') not in ('open', 'operating'):
            continue
        if not b.get('source_url') or not b.get('checked_at'):
            continue
        address_key = _norm(address)
        addresses.add(address_key)
        rating = b.get('rating')
        if isinstance(rating,(int,float)) and not isinstance(rating,bool) and math.isfinite(rating) and 0 < rating <= 5:
            normalized_rating = round(float(rating),1)
            if address_key in ratings and ratings[address_key] != normalized_rating:
                rating_conflicts.add(address_key)
                ratings.pop(address_key,None)
            elif address_key not in rating_conflicts:
                ratings[address_key] = normalized_rating
        key = (b['source_url'], b['checked_at'])
        sources[key] = dict(url=key[0], checked_at=key[1], kind='public_maps_ssr', scope=scope, city=city, completeness='partial')
    # Proof is a caller-validated authoritative inventory, NOT a search total.
    # Matching scope, enumerated IDs and physical count are all mandatory.
    exact=None
    valid_ids={str(b.get('org_id')) for b in branches if _norm(b.get('address','')) in addresses
               and str(b.get('chain_id',''))==str(chain_id) and b.get('status') in ('open','operating')
               and b.get('source_url') and b.get('checked_at')}
    if (isinstance(proof,dict) and proof.get('kind')=='authoritative_city_chain_inventory'
            and proof.get('authoritative') is True and proof.get('complete') is True
            and proof.get('scope')==scope and _norm(proof.get('city',''))==_norm(city)
            and str(proof.get('chain_id',''))==str(chain_id)
            and type(proof.get('total')) is int and proof['total']==len(addresses)
            and isinstance(proof.get('org_ids'),list)
            and all(isinstance(v,str) and v.isdigit() for v in proof['org_ids'])
            and len(proof['org_ids'])==len(set(proof['org_ids']))==len(addresses)
            and set(proof['org_ids'])==valid_ids and proof.get('source_url') and proof.get('checked_at')):
        exact=proof['total']
        sources[(proof['source_url'],proof['checked_at'])]=dict(url=proof['source_url'],checked_at=proof['checked_at'],kind=proof['kind'],scope=scope,city=city,completeness='complete')
    return dict(schema_version=1, chain_id=str(chain_id), city=city,
                scope=scope, observed_city_minimum=len(addresses),
                exact_city_count=exact, total_network_count=None,
                observed_city_rating_mean=round(sum(ratings.values())/len(ratings),2) if ratings else None,
                observed_city_rated_count=len(ratings),
                rating_conflicting_address_count=len(rating_conflicts),
                rating_mean_scope='observed_moscow_region_branches' if scope=='moscow_region' else 'observed_city_branches',
                completeness='complete' if exact is not None else 'partial', sources=list(sources.values()),
                limitations=[] if exact is not None else ['Ограниченная SSR-выдача: полнота перечисления не доказана',
                             'Точное число в выбранной географии и общий размер сети неизвестны' if scope=='moscow_region' else 'Точное число в городе и общий размер сети неизвестны; город не включает область'])


def apply_count_evidence(record, settings=None):
    """Add structured evidence without changing legacy minimum semantics."""
    evidence = count_evidence(record['branch_evidence'], record['city'], record['chain_id'], record.get('network_exact_proof'), (settings or {}).get('include_moscow_region',record.get('branch_scope')=='moscow_region'))
    record['network_count_evidence'] = evidence
    record['branches_min'] = evidence['observed_city_minimum']
    record['branches_exact'] = evidence['exact_city_count'] is not None
    record['branch_scope'] = evidence['scope']
    record['branch_scope_caption'] = 'Москва и Московская область' if evidence['scope']=='moscow_region' else record['city']
    record['branches_display'] = (f"{evidence['exact_city_count']} · {record['branch_scope_caption']}" if record['branches_exact']
                                 else f"≥{record['branches_min']} · {record['branch_scope_caption']} (минимум; точно неизвестно)")
    record['rating_mean'] = evidence['observed_city_rating_mean']
    record['rating_mean_count'] = evidence['observed_city_rated_count']
    record['rating_mean_scope'] = evidence['rating_mean_scope']
