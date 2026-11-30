"""Narrow, clean-room decoder of public Maps search business arrays.

Schema references (not copied code): gosom/google-maps-scraper gmaps/multiple.go
and entry.go (MIT). Only JSON, never JavaScript evaluation. No requests here.
Unknown/missing phone or website is NOT proof of absence: require both present.
"""
import json
import re
from bs4 import BeautifulSoup

MAX_BYTES = 4_000_000

def at(value, *path):
    for index in path:
        if not isinstance(value, list) or index >= len(value):
            return None
        value = value[index]
    return value

def businesses(payload):
    """Only the documented search result envelope; no recursive discovery."""
    if not isinstance(payload, str) or len(payload) > MAX_BYTES:
        return []
    try:
        data = json.loads(payload.removeprefix(")]}'\n"))
    except (ValueError, RecursionError):
        return []
    items = at(data, 0, 1)
    if not isinstance(items, list) or not 2 <= len(items) <= 256:
        return []
    return [at(item, 14) for item in items[1:] if isinstance(at(item, 14), list)]

def page_businesses(text):
    if len(text) > MAX_BYTES:
        return []
    scripts = BeautifulSoup(text, 'html.parser').find_all('script')
    matches = []
    for script in scripts:
        raw = script.string or ''
        match = re.search(r'(?:window\.)?APP_INITIALIZATION_STATE\s*=\s*', raw)
        if match:
            matches.append(raw[match.end():])
    if len(matches) != 1:
        return []
    try:
        data, end = json.JSONDecoder().raw_decode(matches[0])
        if not matches[0][end:].lstrip().startswith(';'):
            return []
        return businesses(at(data, 3, 1))
    except (ValueError, RecursionError):
        return []

def facts(business):
    """A complete positive-contact observation, never absence inference."""
    fid = at(business, 10)
    name = at(business, 11)
    address = at(business, 2)
    categories = at(business, 13)
    site = at(business, 7, 0)
    phones = at(business, 178)
    rating = at(business, 4, 7)
    reviews = at(business, 4, 8)
    if not isinstance(fid, str) or not re.fullmatch(r'0x[0-9a-f]+:0x[0-9a-f]+', fid):return None
    if not isinstance(name, str) or not name.strip():return None
    if not isinstance(address, list) or not 1 <= len(address) <= 12 or any(not isinstance(v, str) or not v.strip() for v in address):return None
    if not isinstance(categories, list) or not 1 <= len(categories) <= 30 or any(not isinstance(v, str) or not v.strip() for v in categories):return None
    if not isinstance(site, str) or not site.strip():return None
    if not isinstance(phones, list) or not 1 <= len(phones) <= 10:return None
    numbers = [at(p, 0) for p in phones]
    if any(not isinstance(p, str) or not re.fullmatch(r'[+\d\s().-]+', p) for p in numbers):return None
    if type(rating) not in (int, float) or not 0 < rating <= 5:return None
    if type(reviews) is not int or reviews <= 0:return None
    return dict(fid=fid,name=name.strip(),address=', '.join(address),categories=categories[:],site=site,phones=numbers,rating=rating,reviews=reviews)
