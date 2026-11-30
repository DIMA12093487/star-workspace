"""Pure helpers for evidence-backed geography and spatial search seeds."""
import math
import re
import unicodedata


def _normalized(value):
    return ' '.join(re.findall(r'[^\W_]+', value.casefold().replace('ё', 'е')))


def _street(street, address):
    if not isinstance(street, str) or not isinstance(address, str) or len(street) > 120:
        return None
    if any(unicodedata.category(c).startswith('C') for c in street):
        return None
    if re.search(r'://|//|www\.|[\w-]+\.(?:[a-z]{2,}|рф)(?:\b|/)', street, re.I):
        return None
    normalized = _normalized(street)
    return normalized if normalized and f' {normalized} ' in f' {_normalized(address)} ' else None


def _org_id(value):
    return str(value) if type(value) in (str, int) and re.fullmatch(r'[0-9]+', str(value)) else None


def _coordinates(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    if any(type(v) not in (int, float) or not -bound <= v <= bound
           for v, bound in zip(value, (180, 90))):
        return None
    return [float(v) for v in value]


def geography_by_identity(objects):
    """Return raw SSR geography keyed by exact (organization ID, full address)."""
    result = {}
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        org_id = _org_id(obj.get('id')) or _org_id(obj.get('businessId'))
        address, coords = obj.get('fullAddress'), _coordinates(obj.get('coordinates'))
        composite = obj.get('compositeAddress')
        street = composite.get('street') if isinstance(composite, dict) else None
        if (org_id and isinstance(obj.get('ratingData'), dict) and coords
                and _street(street, address)):
            result[(org_id, address)] = {'coordinates': coords, 'street': street}
    return result


def _vector(coords):
    lon, lat = map(math.radians, coords)
    return (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat))


def _distance(a, b):
    # Squared chord distance has the same ordering as great-circle distance.
    return sum((x - y) ** 2 for x, y in zip(a, b))


def spread_refinements(rows, limit=5):
    """Select farthest-first streets; input order breaks distance ties."""
    if type(limit) is not int or limit <= 0:
        return []
    limit = min(limit, 5)
    candidates, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        coords = _coordinates(row.get('coordinates'))
        street = _street(row.get('street'), row.get('address'))
        if (not coords or not street or not _org_id(row.get('id')) or street in seen
                or not all(isinstance(row.get(k), str) and row[k].strip()
                           for k in ('source_url', 'checked_at'))):
            continue
        seen.add(street)
        candidates.append((row, coords, _vector(coords)))
    if not candidates:
        return []
    center = tuple(sum(item[2][axis] for item in candidates) / len(candidates) for axis in range(3))
    selected = []
    while candidates and len(selected) < limit:
        best = max(range(len(candidates)), key=lambda i: min(
            _distance(candidates[i][2], point[2]) for point in selected)
            if selected else _distance(candidates[i][2], center))
        selected.append(candidates.pop(best))
    return [dict(org_id=str(row['id']), address=row['address'], refinement=row['street'],
                 coordinates=coords, source_url=row['source_url'], checked_at=row['checked_at'],
                 strategy='spatially_spread') for row, coords, _ in selected]
