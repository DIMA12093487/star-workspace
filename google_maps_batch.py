"""Bounded opt-in public Maps batch acquisition used by the production Reader.

Only business envelope [0][1][1:][14]; no recursive payload traversal.
Missing fields are unknown, never absence. Full detail/contact fallback required.
Transport requires an injected shared source gate; never creates/resets one.
"""
import ipaddress
import json
import math
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlparse

from maps_reader import safe_link, resolve_public

MAX_BYTES = 4_000_000
FID = re.compile(r'0x[0-9a-f]{1,16}:0x[0-9a-f]{1,16}')
GOOGLE = {'google.com', 'www.google.com', 'maps.google.com'}
PB = ('!4m12!1m3!1d3826.902183192154!2d37.6173!3d55.7558!2m3!1f0!2f0!3f0!3m2!1i600!2i800!4f14.0!7i20!8i0'
      '!10b1!12m22!1m3!18b1!30b1!34e1!2m3!5m1!6e2!20e3!4b0!10b1!12b1!13b1!16b1!17m1!3e1!20m3!5e2!6b1!14b1!46m1!1b0'
      '!96b1!19m4!2m3!1i360!2i120!4i8')

class BatchUnavailable(Exception):
    pass

class BatchBlocked(BatchUnavailable):
    pass

def at(value, *path):
    for index in path:
        if not isinstance(value, list) or not 0 <= index < len(value):
            return None
        value = value[index]
    return value

def texts(value, maximum):
    return (isinstance(value, list) and 1 <= len(value) <= maximum
            and all(isinstance(x, str) and 0 < len(x.strip()) <= 2048 for x in value))

def own_site(value):
    """One own website slot, optional one recognized Google URL wrapper.

    Pure structural public-URL validation; destination DNS is checked/pinned by
    unchanged contact HTTP before fetching. Never request the redirect wrapper.
    """
    relative_wrapper = isinstance(value, str) and value.startswith(('/url?', '/local_url?'))
    if relative_wrapper:
        # Resolve only the observed source-owned wrapper; never request it.
        value = 'https://maps.google.com' + value
    if not safe_link(value):
        return None
    u = urlparse(value)
    provenance = {'path': [7, 0], 'form': 'direct', 'dns_checked': False}
    if u.hostname in GOOGLE:
        if u.path not in ('/url', '/local_url'):
            return None
        pairs = parse_qs(u.query, keep_blank_values=True, max_num_fields=32)
        targets = pairs.get('q', []) + pairs.get('url', [])
        if len(targets) != 1 or not safe_link(targets[0]):
            return None
        value = targets[0]
        if urlparse(value).hostname in GOOGLE:
            return None
        provenance['form'] = 'google_redirect_target'
    return {'url': value, 'provenance': provenance}

def observed_link(fid, value):
    if not safe_link(value):
        return None
    u = urlparse(value)
    if u.scheme != 'https' or u.hostname not in GOOGLE or not u.path.startswith('/maps/place/'):
        return None
    # Exact FID token, not derived CID or substring/prefix equivalence.
    tokens = re.findall(r'0x[0-9a-f]+:0x[0-9a-f]+', unquote(value))
    return value if tokens == [fid] else None

def decode_payload(payload, *, observed_feed_links=None):
    """Bounded pure decoder; exact-FID feed join is optional and external.

    Returns JSON-safe company facts and diagnostics only, never raw payload.
    A caller must keep original detail/contact fallback for needs_detail rows.
    """
    result = {'rows': [], 'diagnostics': {'outcome': 'unknown', 'conflicts': 0,
              'business_arrays': 0, 'site_slot_schemas': {}}}
    if not isinstance(payload, (str, bytes)):
        return result
    if isinstance(payload, str):
        payload = payload.encode('utf-8')
    if len(payload) > MAX_BYTES:
        return result
    try:
        text = payload.decode('utf-8')
        if text.startswith(")]}'\n"):
            text = text[5:]
        data = json.loads(text)
    except (ValueError, UnicodeError, RecursionError):
        return result
    items = at(data, 0, 1)
    if not isinstance(items, list) or not 2 <= len(items) <= 256:
        return result
    links = observed_feed_links if isinstance(observed_feed_links, dict) and len(observed_feed_links) <= 256 else {}
    rows = {}
    for item in items[1:]:
        b = at(item, 14)
        if not isinstance(b, list):
            continue
        result['diagnostics']['business_arrays'] += 1
        fid, name, address = at(b, 10), at(b, 11), at(b, 2)
        if not (isinstance(fid, str) and FID.fullmatch(fid) and isinstance(name, str)
                and 0 < len(name.strip()) <= 512 and texts(address, 12)):
            continue
        if fid in rows:
            rows[fid]['conflict'] = True
            result['diagnostics']['conflicts'] += 1
            continue
        slot = at(b, 7)
        schema = type(slot).__name__ + ':' + type(at(b, 7, 0)).__name__
        schemas = result['diagnostics']['site_slot_schemas']
        schemas[schema] = schemas.get(schema, 0) + 1
        try:
            site = own_site(at(b, 7, 0))
        except (ValueError, TypeError):
            site = None
        rating, reviews = at(b, 4, 7), at(b, 4, 8)
        rating = rating if type(rating) in (int, float) and math.isfinite(rating) and 0 <= rating <= 5 else None
        reviews = reviews if type(reviews) is int and 0 <= reviews <= 10**9 else None
        # Contradictory metric pair is unknown, not an explicit unrated verdict.
        if rating is not None and reviews is not None and ((rating == 0) != (reviews == 0)):
            rating = reviews = None
        categories = at(b, 13)
        categories = categories if texts(categories, 30) else None
        phone_slot = at(b, 178)
        phones = [at(x, 0) for x in phone_slot] if isinstance(phone_slot, list) and 1 <= len(phone_slot) <= 10 else []
        phones = phones if phones and all(isinstance(x, str) and len(x) <= 64 and re.fullmatch(r'[+\d\s().-]+', x) and 7 <= len(re.sub(r'\D', '', x)) <= 15 for x in phones) else None
        link = observed_link(fid, links.get(fid))
        rows[fid] = dict(fid=fid, name=name.strip(), address=', '.join(address), rating=rating,
            reviews=reviews, categories=categories, phones=phones, site=site,
            observed_maps_url=link, derived_cid=str(int(fid.split(':')[1], 16)),
            derived_cid_is_observed_url=False, conflict=False,
            provenance={'envelope': '[0][1][1:][14]', 'identity': [10, 11, 2],
                        'rating': [4, 7], 'reviews': [4, 8], 'phones': [178], 'categories': [13]})
    for row in rows.values():
        if row['conflict']:
            for key in ('rating', 'reviews', 'categories', 'phones', 'site', 'observed_maps_url'):
                row[key] = None
        row['needs_detail'] = (row['conflict'] or any(row[k] is None for k in
            ('rating', 'reviews', 'categories', 'phones', 'site', 'observed_maps_url')) or row['rating'] == 0)
        row['contact_fallback_required'] = True
    result['rows'] = list(rows.values())[:20]
    result['diagnostics']['outcome'] = 'decoded'
    return result

class PublicBatchTransport:
    """Isolated sequential HTTPS only; caller owns shared sticky source gate.

    No standalone default gate, retries, redirects, cookies or proxy. Gate must
    also coordinate the owning browser/source; production wiring is not supplied.
    Temporary body is deleted even on failure; only decoded facts are returned.
    """
    def __init__(self, *, source_gate, scratch_dir):
        if source_gate is None or getattr(source_gate, 'minimum', 0) < .7:
            raise ValueError('Inject shared source gate with minimum >= 0.7s')
        for name in ('slot', 'block', 'failure', 'success'):
            if not callable(getattr(source_gate, name, None)):
                raise ValueError('Incomplete source gate')
        self.gate = source_gate
        self.scratch = Path(scratch_dir)
        if not self.scratch.is_dir():
            raise ValueError('Existing isolated scratch directory required')

    def fetch(self, query, *, observed_feed_links=None, should_stop=None):
        should_stop=should_stop or (lambda:False)
        if should_stop():raise BatchUnavailable('Cancelled before public batch')
        if not isinstance(query, str) or not 1 <= len(query) <= 200 or re.search(r'[\x00-\x1f\x7f]', query):
            raise ValueError('Invalid query')
        started = time.monotonic()
        deadline = started + 30
        url = 'https://maps.google.com/search?' + urlencode(dict(tbm='map', authuser='0', hl='ru', q=query, pb=PB))
        with self.gate.slot(deadline, BatchUnavailable, BatchBlocked):
            if should_stop():raise BatchUnavailable('Cancelled before public DNS')
            ips = resolve_public('maps.google.com', 443)
            if not ips or any(not ipaddress.ip_address(x).is_global for x in ips):
                raise BatchUnavailable('Public DNS required')
            ip = next((x for x in ips if ':' not in x), ips[0])
            pin = '[' + ip + ']' if ':' in ip else ip
            remaining = deadline - time.monotonic()
            if should_stop():raise BatchUnavailable('Cancelled before public dispatch')
            if remaining <= 0:
                raise BatchUnavailable('Deadline exhausted')
            with tempfile.TemporaryDirectory(dir=self.scratch) as tmp:
                body_path, headers_path = Path(tmp)/'body', Path(tmp)/'headers'
                dispatch = time.monotonic()
                try:
                    proc = subprocess.run(['curl', '--noproxy', '*', '-sS', '--max-redirs', '0',
                        '--proto', '=https', '--connect-timeout', '5', '--max-time', str(remaining),
                        '--max-filesize', str(MAX_BYTES), '--resolve', 'maps.google.com:443:' + pin,
                        '--dump-header', str(headers_path), '--output', str(body_path), url],
                        capture_output=True, timeout=remaining)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    self.gate.failure()
                    raise BatchUnavailable('Bounded transport failed') from exc
                headers = headers_path.read_bytes()[:65536] if headers_path.exists() else b''
                body = b''
                if body_path.exists():
                    with body_path.open('rb') as f:
                        body = f.read(MAX_BYTES + 1)
                statuses = re.findall(rb'HTTP/\S+ (\d+)', headers)
                status = int(statuses[-1]) if statuses else 0
                lower = body.lower()
                blocked = status in (403, 429) or re.search(rb'(?im)^retry-after:', headers) or any(
                    x in lower or x in headers.lower() for x in (b'captcha', b'unusual traffic',
                    b'our systems have detected', b'consent.google.com', b'before you continue to google', b'/sorry/'))
                if blocked:
                    self.gate.block('Google public batch source block; operator action required')
                    raise BatchBlocked('Google public batch source block; no retry')
                if proc.returncode or status != 200 or len(body) > MAX_BYTES:
                    self.gate.failure()
                    raise BatchUnavailable('HTTP/size/transport stop: ' + str(status))
                self.gate.success()
                if should_stop():raise BatchUnavailable('Cancelled after public batch')
                result = decode_payload(body, observed_feed_links=observed_feed_links)
                result['transport'] = dict(status=status, bytes=len(body), http_seconds=time.monotonic()-dispatch,
                    elapsed_seconds=time.monotonic()-started, request_start_monotonic=dispatch)
                return result
