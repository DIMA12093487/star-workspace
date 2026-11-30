"""2GIS public saved-DOM reader. No private state/API keys or login required.

Selectors are verified against the Moscow capture, not a stable provider API.
Unknown markup fails closed. A transport must be explicitly injected; this
module never launches a browser or silently substitutes an empty result.
"""
import base64
import copy
from search_checkpoint import saved_settings_match
import re
import time
from urllib.parse import urljoin, urlparse, unquote, quote

from bs4 import BeautifulSoup
import maps_reader as m

BASE = 'https://2gis.ru'
class RetryableTransport(m.p.Unavailable):
    """A confirmed transient transport failure, not an unsupported document."""

LIMITATIONS = ['Only Moscow city is supported; no Moscow-region or city-slug guessing.',
    'Visible public anchors are bounded coverage, not an exhaustive city directory.',
    'Ratings count is distinct from written reviews; city branch counts are unknown.',
    'Live transport and virtual-scroll exhaustion are not verified by offline captures.']


def firm(value):
    if not isinstance(value, str) or re.search(r'[\x00-\x20\x7f\\]', value):
        return None
    try: absolute = urljoin(BASE, value)
    except ValueError: return None
    if not m.safe_link(absolute): return None
    u = urlparse(absolute)
    match = re.fullmatch(r'/([a-z][a-z0-9_-]*)/firm/([0-9]+)(?:/tab/[a-z]+)?/?', u.path)
    if u.scheme != 'https' or u.netloc != '2gis.ru' or not match:
        return None
    city, ident = match.groups()
    return dict(key='2gis:'+ident, source='2gis', firm_id=ident,
                maps_url=f'{BASE}/{city}/firm/{ident}', city_slug=city)


def document(text):
    if not isinstance(text, str) or not text.strip():
        raise m.p.Unavailable('2GIS: empty source document')
    doc = BeautifulSoup(text, 'html.parser')
    for node in doc.select('script,style,template,noscript'):
        node.decompose()
    visible = doc.get_text(' ', strip=True)
    if doc.select('iframe[src*="captcha"],form[action*="captcha"]') or re.search(
            r'captcha\.2gis|подтвердите.{0,30}(?:не робот|человек)|слишком много запросов|too many requests|access denied', visible, re.I):
        raise m.p.Blocked('2GIS: CAPTCHA/access restriction; no bypass')
    return doc


def number(nodes, pattern, cast):
    values = []
    for node in nodes:
        text = node.get_text(' ', strip=True).replace('\xa0', ' ')
        match = re.fullmatch(pattern, text)
        if not match:
            return None
        values.append(cast(match.group(1).replace(' ', '').replace(',', '.')))
    return values[0] if values and len(set(values)) == 1 else None


def metrics(scope):
    rating = number(scope.select('._y10azs'), r'([0-5](?:[.,][0-9]+)?)', float)
    if rating is not None and not 0 < rating <= 5:
        rating = None
    return dict(rating=rating, rating_status='rated' if rating is not None else 'unknown',
                ratings_count=number(scope.select('._jspzdm'), r'\(([0-9]+(?: [0-9]{3})*)\)', int), reviews=None)


def parse_search(text):
    doc = document(text)
    rows = {}
    for anchor in doc.select('a[href]'):
        row = firm(anchor['href'])
        if not row or '/tab/' in urlparse(anchor['href']).path:
            continue
        if row['key'] in rows:
            continue
        # Only a smallest known card with exactly this firm's identity may
        # contribute metrics. Never ascend into a neighbouring card/list.
        scope = anchor.find_parent(class_='_1kf6gff')
        ids = {f['key'] for a in scope.select('a[href]') if (f := firm(a['href']))} if scope else set()
        row.update(metrics(scope) if ids == {row['key']} else dict(rating=None, ratings_count=None, reviews=None, rating_status='unknown'))
        row['name'] = anchor.get_text(' ', strip=True)
        rows[row['key']] = row
    if not rows:
        raise m.p.Unavailable('2GIS: no supported firm anchors; not evidence of zero businesses')
    return list(rows.values())


def public_destination(href):
    """Read only first public URL line of an observed redirect, never telemetry.

    Incremental base64 decoding stops at its first newline; no JSON, private
    state, API credential or tracking payload is decoded or retained.
    """
    if not isinstance(href, str): return None
    try: parsed = urlparse(href)
    except ValueError: return None
    if parsed.netloc == 'link.2gis.ru':
        payload = unquote(urlparse(href).path.rsplit('/', 1)[-1])
        first = bytearray()
        try:
            for i in range(0, min(len(payload), 8192), 4):
                chunk = base64.b64decode(payload[i:i+4], validate=True)
                if b'\n' in chunk:
                    first.extend(chunk.split(b'\n', 1)[0])
                    return m.safe_link(first.decode('utf8'))
                first.extend(chunk)
        except (ValueError, UnicodeError):
            pass
        return None
    return m.safe_link(href)


def parse_detail(text, seed):
    doc = document(text)
    headers = doc.select('h1')
    canonical = doc.select_one('link[rel="canonical"][href]')
    identity = firm(canonical['href']) if canonical else None
    if len(headers) != 1 or not identity or identity['maps_url'] != seed['maps_url'] or urlparse(canonical['href']).path.rstrip('/') != urlparse(seed['maps_url']).path:
        raise m.p.Unavailable('2GIS: selected firm identity/header not confirmed')
    h = headers[0]
    scope = h.find_parent(class_='_18lzknl')
    if scope is None or not h.get_text(' ', strip=True):
        raise m.p.Unavailable('2GIS: unsupported detail layout')
    scoped_ids = {f['key'] for a in scope.select('a[href]') if (f := firm(a['href']))}
    if scoped_ids - {seed['key']}:
        raise m.p.Unavailable('2GIS: ambiguous selected-firm scope')
    review_links = [a for a in scope.select('a[href]') if (f := firm(a['href'])) and f['key'] == seed['key'] and urlparse(a['href']).path.endswith('/tab/reviews')]

    row = dict(identity, name=h.get_text(' ', strip=True), **metrics(h.parent))
    row['reviews'] = number(review_links, r'Отзывы\s+([0-9]+(?: [0-9]{3})*)', int)
    addresses = [a.get_text(' ', strip=True) for a in scope.select('a[href]') if re.fullmatch(r'/[a-z_-]+/geo/[0-9]+', urlparse(a['href']).path)]
    locality = [a.get_text(' ', strip=True) for a in scope.select('._1p8iqzw')]
    row.update(address=', '.join(dict.fromkeys(addresses+locality)),
               categories=[a.get_text(' ', strip=True) for a in h.parent.select('._1idnaau')],
               phones=[], emails=[], telegram=[], whatsapp=[], vk=[], site=None,
               branches=None, branches_total=None, branches_exact=False,
               branches_observed_min=1 if addresses and m.is_in_scope(', '.join(addresses+locality), 'Москва', False) else None, preparation_status='partial',
               notes=['City branch count not verified; masked contacts are unknown.'],
               evidence=[dict(url=row['maps_url'],kind='2gis_public_detail',checked_at=m.p.stamp())])
    branch_links = [a for a in scope.select('a[href]') if re.fullmatch(r'/[a-z_-]+/branches/[0-9]+', urlparse(a['href']).path)]
    row['branches_total'] = number(branch_links, r'([0-9]+)\s+филиал(?:ов|а)?', int)
    for a in scope.select('a[href]'):
        href = a['href']
        if href.startswith('mailto:'):
            address = href[7:].split('?', 1)[0]
            if re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', address):
                row['emails'].append(address)
        elif href.startswith('tel:') and re.fullmatch(r'\+?[0-9 ()-]{10,22}', href[4:]) and not re.search(r'\.\.\.|…|\*', a.get_text()):
            row['phones'].append(href[4:])
        else:
            dest = public_destination(href)
            if not dest:
                continue
            for channel in ('telegram', 'whatsapp', 'vk'):
                if m.valid_public_channel(dest, channel):
                    row[channel].append(dest)
            caption = a.get_text(' ', strip=True).casefold().removesuffix('/')
            caption = re.sub(r'^https?://', '', caption).removeprefix('www.')
            host = (urlparse(dest).hostname or '').casefold().removeprefix('www.')
            website_label = a.get_text(' ', strip=True) in ('Перейти на сайт', 'Сайт', 'Сайт компании')
            domain_label = bool(host and '.' in host and caption == host)
            if not row['site'] and (website_label or domain_label) and m.advertised_site({'site': dest}):
                row['site'] = dest
    for key in ('phones','emails','telegram','whatsapp','vk'):
        row[key] = sorted(set(row[key]))
    return row


def rejection(row, s):
    """All enabled predicates are strict; unknown is never zero/unrated."""
    if not m.is_in_scope(row.get('address', ''), s['city'], False):
        return 'outside_city'
    if s['hide_networks'] or (s['branches_enabled'] and
            (s['branches_min'] > 1 or s['branches_max'] is not None or row.get('branches_observed_min') != 1)):
        return 'branch_count_unverified'
    checks = []
    for field in ('rating', 'reviews'):
        if not s[field+'_enabled']:
            continue
        value = row.get(field)
        valid = type(value) in (int, float) and value >= 0
        if field == 'rating':
            valid = valid and value <= 5
            ok = valid and s['rating_min'] <= value <= s['rating_max']
        else:
            valid = valid and type(value) is int
            ok = valid and value >= s['reviews_min'] and (not s['reviews_max_enabled'] or value <= s['reviews_max'])
        checks.append((field+'_unknown' if not valid else field+'_filter', ok))
    if checks and not (any(ok for _, ok in checks) if s['weak_match'] == 'any' else all(ok for _, ok in checks)):
        return next(reason for reason, ok in checks if not ok)
    if s['site_enabled'] and ((s['site_mode'] == 'with' and not row.get('site')) or (s['site_mode'] == 'without' and row.get('site'))):
        return 'site_filter'
    if s['phone_required'] and not row.get('phones'):
        return 'phone_required'
    if s['contact_filters_version']>=2 or s.get('telegram_channel_required') or s.get('vk_community_required') or s.get('telegram_bot_required'):
        from social_contact_types import message_contact_failure
        failure=message_contact_failure(row,s)
        return 'message_contacts_filter' if failure=='message_required' else failure
    contacts = [bool(row.get(k)) for k in ('emails','telegram','whatsapp','vk') if s[{'emails':'email_required'}.get(k, k+'_required')]]
    if contacts and not (all(contacts) if s['message_match'] == 'all' else any(contacts)):
        return 'message_contacts_filter'
    return None


def search_urls(s):
    if m.p.norm(s['city']) != 'москва' or s['include_moscow_region']:
        raise ValueError('2GIS: unsupported geography; public city resolver required')
    queries = m.effective_queries(s)
    if queries == ['']:
        return [BASE+'/moscow/rubrics']
    return [BASE+'/moscow/search/'+quote(q, safe='') for q in queries]


def search_url_allowed(url, seeds):
    if not isinstance(url, str) or not m.safe_link(url): return False
    u = urlparse(url)
    if u.params or ';' in url.split('?', 1)[0]: return False
    paths = {urlparse(x).path for x in seeds}
    path = _search_base(u.path)
    if path is None: return False
    return u.scheme == 'https' and u.netloc == '2gis.ru' and path in paths and not u.fragment and (not u.query or bool(re.fullmatch(r'page=[1-9][0-9]*', u.query)))


def _search_base(path):
    """Strip paging only; retain the observed term and optional rubric identity."""
    match = re.fullmatch(r'(/moscow/search/([^/]+)(?:/rubricId/[1-9][0-9]*)?)(?:/page/[1-9][0-9]*)?', path)
    if not match or not search_term_allowed(match[2]): return None
    if '/rubricId/' in path:
        # Newly supported routes accept a single URL-encoded term, never
        # malformed/nested escapes or raw URL delimiters/tokens.
        if not re.fullmatch(r'(?:[A-Za-z0-9_.~-]|%[0-9A-Fa-f]{2})+', match[2]): return None
        if '%' in unquote(match[2]): return None
    return match[1]


def search_term_allowed(value):
    decoded = unquote(value)
    return bool(decoded.strip() and decoded not in ('.', '..') and not re.search(r'[/\\?#\x00-\x1f\x7f]', decoded))


def catalog_url_allowed(url):
    """Only the public Moscow index and indexed numeric subrubric route.

    Route shapes are known; individual IDs are always read from the DOM.
    No tracker, query, fragment, guessed category or alternate host.
    """
    if not isinstance(url, str) or not m.safe_link(url): return False
    u = urlparse(url)
    return bool(u.scheme == 'https' and u.netloc == '2gis.ru' and not u.query and not u.fragment
                and not u.params and ';' not in url
                and re.fullmatch(r'/moscow/rubrics(?:/subrubrics/[0-9]+)?', u.path))


def traversal_link_allowed(url, parent):
    # Cross-query discovery is possible only from an observed catalog page.
    if catalog_url_allowed(parent):
        return catalog_url_allowed(url) or traversal_link_allowed(url, url)
    if not isinstance(parent, str) or not m.safe_link(parent): return False
    root = BASE + re.sub(r'/page/[1-9][0-9]*$', '', urlparse(parent).path)
    return search_url_allowed(parent, [root]) and search_url_allowed(url, [root])


def anchor_observed_visible(a):
    """DOM-only fallback; real transport stamps computed-hidden anchors.

    Saved synthetic HTML cannot resolve CSS. Only the owned browser snapshot
    supplies that guarantee; this function must preserve its hidden marker.
    """
    return not any(n.has_attr('hidden') or n.get('aria-hidden') == 'true' or
                   re.search(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)', n.get('style', ''), re.I)
                   for n in [a, *a.parents] if getattr(n, 'attrs', None) is not None)


def traversal_links(text, parent):
    links = []
    for a in document(text).select('a[href]'):
        if not anchor_observed_visible(a):
            continue
        href = a['href']
        if not isinstance(href, str) or re.search(r'[\x00-\x20\x7f\\]', href): continue
        try:
            if any(unquote(segment) in ('.', '..') for segment in urlparse(href).path.split('/')): continue
            url = urljoin(parent, href)
        except ValueError: continue
        if traversal_link_allowed(url, parent) and url != parent and url not in links:
            links.append(url)
    return links


def parse_catalog(text, url):
    """Generic anchor contract, NOT a claim of observed catalog layout."""
    if not catalog_url_allowed(url): raise m.p.Unavailable('2GIS: unsupported catalog URL')
    links = traversal_links(text, url)
    if not links: raise m.p.Unavailable('2GIS: no supported catalog anchors; coverage unknown')
    return links


def enrich_website(row, fetch, cancel):
    """At most homepage + two observed same-origin contact links.

    Callback must enforce public DNS/redirects, byte and time limits (e.g.
    maps_reader.SafeHTTP.get). This reader never creates a network client.
    Existing contacts survive unavailable/blocked website enrichment.
    """
    site = m.safe_link(row.get('site'))
    if not site or fetch is None: return
    def origin(url):
        u = urlparse(url)
        return (u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80))
    queue = [site]; visited = set()
    while queue and len(visited) < 3:
        if cancel.is_set(): raise m.p.Stopped('cancelled')
        url = queue.pop(0)
        if url in visited: continue
        visited.add(url)
        try:
            response = fetch(url)
            if isinstance(response, str): response = dict(html=response, status=200, url=url)
            if not isinstance(response, dict) or response.get('status', 200) != 200: break
            final = m.safe_link(response.get('url', url))
            if not final or origin(final) != origin(site): break
            html = response.get('html')
            if not isinstance(html, str) or len(html) > 2_000_000: break
            doc = document(html)
            for a in doc.select('a[href]'):
                href = a['href']
                if href.startswith('mailto:'):
                    email = href[7:].split('?', 1)[0]
                    if re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email): row['emails'].append(email)
                elif href.startswith('tel:') and re.fullmatch(r'\+?[0-9 ()-]{10,22}', href[4:]):
                    row['phones'].append(href[4:])
                else:
                    dest = m.safe_link(urljoin(final, href))
                    if not dest: continue
                    for channel in ('telegram','whatsapp','vk'):
                        if m.valid_public_channel(dest, channel): row[channel].append(dest)
                    if origin(dest) == origin(site) and not urlparse(dest).fragment and re.search(r'контакт|contact', a.get_text(' ', strip=True), re.I) and dest not in visited and dest not in queue:
                        if len(queue) < 2: queue.append(dest)
            row['evidence'].append(dict(url=final, kind='company_website', checked_at=m.p.stamp()))
        except (m.p.Unavailable, m.p.Blocked, OSError, TimeoutError):
            row['notes'].append('Company website unavailable; existing public contacts preserved.')
            break
    for key in ('phones','emails','telegram','whatsapp','vk'): row[key] = sorted(set(row[key]))


class Reader:
    """Inject fetch(url)->HTML or {html,status,url,complete}.

    complete=False preserves a partial virtual frame's URL and all its rows.
    Never provide only the last virtual frame as complete. No implicit browser.
    """
    def __init__(self, local_known=None, evidence_dir=None, fetch=None, *, website_fetch=None):
        self.local_known = local_known or (lambda: set())
        self.fetch = fetch
        self.website_fetch = website_fetch
        self.evidence_dir = evidence_dir  # compatibility; no raw/private dumps

    def run(self, settings, progress_callback, cancel, resume=None):
        s = m.validate_settings(settings); seeds = search_urls(s); started = time.monotonic()
        unrestricted = seeds == [BASE+'/moscow/rubrics']
        # Strict requirements must qualify actual enriched contacts before a
        # candidate occupies a target slot. Otherwise defer all contact I/O.
        contact_required = any(s.get(k) for k in ('phone_required', 'email_required',
            'telegram_required', 'telegram_channel_required', 'telegram_bot_required',
            'whatsapp_required', 'vk_required', 'vk_community_required'))
        state = dict(source='2gis', version=1, settings=s, results=[], seen=[], pending=[],
            contact_prepared=[],
            seeds=seeds[:], visited=[], reason='process_restart', source_retryable=False,
            rejection_counts={}, progress=dict(stage='collecting', source='2gis', fetched=0,
            discovered=0, reviewed=0, detailed=0, candidates=0, accepted=0, rejected=0, target=s['limit']))
        if unrestricted: state['catalog_edges'] = []
        if resume is not None:
            self._validate_resume(resume, s, seeds); state = copy.deepcopy(resume)
            state['settings']=s
            # Legacy v1 results already ran contact enrichment inline.
            state.setdefault('contact_prepared', [row['key'] for row in state['results']])
        p = state['progress']; results = state['results']; errors = []; social_cache={}
        state.update(reason='process_restart', source_retryable=False)
        p['stage'] = 'preparing' if not contact_required and len(results) >= s['limit'] else 'collecting'
        p.update(preparation_total=len(results), preparation_processed=len(state['contact_prepared']))
        def summary():
            return dict(reason=state['reason'], source_retryable=state['source_retryable'],
                accepted=len(results), requested=s['limit'], shortfall=s['limit']-len(results),
                preparation_pending=len(results)-len(state['contact_prepared']),
                preparation_resumable=(not contact_required and
                    len(results)>len(state['contact_prepared']) and
                    state['reason'] in ('cancelled','process_restart','deadline','collection_budget')),
                limitations=LIMITATIONS, rejection_counts=state['rejection_counts'])
        def publish():
            p.update(accepted=len(results), elapsed_seconds=round(time.monotonic()-started, 3),
                     frontier_size=len(state['pending'])+len(state['seeds']))
            progress_callback(copy.deepcopy(dict(progress=p, results=results, checkpoint=state, summary=summary())))
        def fetch(url):
            if self.fetch is None: raise m.p.Unavailable('2GIS: no public transport configured')
            response = self.fetch(url); p['fetched'] += 1
            if isinstance(response, str): response = dict(html=response, status=200, url=url, complete=True)
            if not isinstance(response, dict): raise m.p.Unavailable('2GIS: invalid transport response')
            status = response.get('status', 200)
            if status in (403, 429) or 'captcha.' in urlparse(response.get('url', url)).netloc:
                raise m.p.Blocked('2GIS: CAPTCHA/403/429; no bypass')
            if type(status) is int and 500 <= status <= 599:
                raise RetryableTransport('2GIS: transient HTTP failure')
            if status != 200 or not isinstance(response.get('html'), str): raise m.p.Unavailable('2GIS: unavailable document')
            final = response.get('url', url)
            if unrestricted or (isinstance(final, str) and '/rubricId/' in urlparse(final).path):
                # Reuse the transport's bounded public rendering-query rules;
                # importing this module neither starts Chrome nor uses network.
                # A named plain-query response cannot adopt rubric scope.
                from dgis_transport import same_public_document
                if not same_public_document(url, final):
                    raise m.p.Unavailable('2GIS: unexpected document redirect')
            document(response['html'])
            return response
        def prepare(row):
            enrich_website(row, self.website_fetch, cancel)
            if s['contact_filters_version'] == 2:
                from social_contact_types import enrich_social_contacts
                def unavailable_preview(url): raise m.p.Unavailable('No public preview transport')
                enrich_social_contacts(row, self.website_fetch or unavailable_preview,
                    social_cache, cancelled=cancel,
                    unavailable=(m.p.Blocked, m.p.Unavailable, OSError, ValueError))
            if cancel.is_set(): raise m.p.Stopped('cancelled')
        status = 'partial'; publish()
        try:
            known = set() if len(results) >= s['limit'] else self.local_known()
            if not isinstance(known, set): raise ValueError('historical dedup must return a set')
        except Exception as exc:
            known = None; status = 'failed'; state['reason'] = 'local_dedup_unavailable'
            errors.append(dict(error='2GIS local dedup: '+type(exc).__name__))
        try:
            while known is not None and (state['pending'] or state['seeds']):
                if len(results) >= s['limit']: break
                if cancel.is_set():
                    status = 'cancelled'; state['reason'] = 'cancelled'; break
                if not s['until_target'] and time.monotonic()-started >= s['budget_seconds']:
                    state['reason'] = 'deadline'; break
                if state['pending']:
                    seed = state['pending'][0]; row = None
                    reason = 'already_known' if seed['key'] in known else None
                    if reason is None and seed['city_slug'] != 'moscow': reason = 'outside_city'
                    if reason is None:
                        row = parse_detail(fetch(seed['maps_url'])['html'], seed)

                        preliminary = dict(s, phone_required=False, email_required=False, telegram_required=False, telegram_channel_required=False, telegram_bot_required=False, whatsapp_required=False, vk_required=False, vk_community_required=False)
                        reason = rejection(row, preliminary)
                        if reason is None and contact_required:
                            prepare(row)
                            reason = rejection(row, s)
                        if reason is None and {k for k in m.p.identity(row) if not k.startswith('name:')} & known:
                            reason = 'already_known'
                    if row is not None: p['detailed'] += 1; p['candidates'] += 1
                    state['pending'].pop(0); state['seen'].append(seed['key']); p['reviewed'] += 1
                    if reason:
                        p['rejected'] += 1
                        state['rejection_counts'][reason] = state['rejection_counts'].get(reason, 0)+1
                    else:
                        results.append(row)
                        if contact_required: state['contact_prepared'].append(row['key'])
                    publish()
                else:
                    url = state['seeds'][0]; response = fetch(url)
                    if unrestricted and catalog_url_allowed(url):
                        next_links = parse_catalog(response['html'], url); rows = []
                    else:
                        rows = parse_search(response['html'])
                        next_links = traversal_links(response['html'], url) if unrestricted else [
                            urljoin(url, a['href']) for a in document(response['html']).select('a[href]')
                            if search_url_allowed(urljoin(url, a['href']), seeds)]
                    queued = set(state['seen']) | {r['key'] for r in state['pending']}
                    fresh = [r for r in rows if r['key'] not in queued]
                    state['pending'].extend(fresh); p['discovered'] += len(fresh)
                    new_links = []
                    for link in next_links:
                        if unrestricted and [url, link] not in state['catalog_edges']:
                            state['catalog_edges'].append([url, link])
                        if link not in state['visited']+state['seeds'] and link not in new_links:
                            new_links.append(link)
                    if unrestricted:
                        # Keep the active source first until complete (resume
                        # provenance depends on it). Fresh observed descendants
                        # precede old sibling menus; searches precede menus.
                        frontier = new_links + state['seeds'][1:]
                        frontier.sort(key=catalog_url_allowed)  # stable source order
                        state['seeds'][1:] = frontier
                    else:
                        state['seeds'].extend(new_links)
                    if response.get('complete', True) is not True:
                        state['reason'] = 'collection_budget'; publish(); break
                    state['seeds'].pop(0); state['visited'].append(url)
                    publish()
            else:
                if known is not None: state['reason'] = 'coverage_limit'
            # Contact preparation has its own finite queue, not the expired
            # collection deadline. Preserve source/cancellation stop reasons.
            if known is not None and status != 'cancelled' and not contact_required:
                p.update(stage='preparing', preparation_total=len(results),
                    preparation_processed=len(state['contact_prepared']))
                publish()
                for row in results:
                    if row['key'] in state['contact_prepared']: continue
                    if cancel.is_set(): raise m.p.Stopped('cancelled')
                    prepare(row)
                    state['contact_prepared'].append(row['key'])
                    p['preparation_processed'] = len(state['contact_prepared'])
                    publish()
            if known is not None and len(results) >= s['limit']:
                status = 'completed'; state['reason'] = 'limit_reached'
        except m.p.Stopped:
            status = 'cancelled'; state['reason'] = 'cancelled'
        except m.p.Blocked as exc:
            status = 'blocked'; state['reason'] = 'source_blocked'; errors.append(dict(error='2GIS: source blocked; no bypass'))
        except (m.p.Unavailable, OSError, TimeoutError) as exc:
            status = 'partial' if results else 'failed'
            state.update(reason='source_unavailable', source_retryable=isinstance(exc, (RetryableTransport, TimeoutError, ConnectionError)))
            errors.append(dict(error='2GIS source unavailable: '+type(exc).__name__))
        p['stage'] = 'finished'; publish()
        return copy.deepcopy(dict(status=status, results=results, progress=p, checkpoint=state, summary=summary(), errors=errors))

    @staticmethod
    def _validate_resume(r, s, seeds):
        def invalid(): raise ValueError('2GIS: incompatible or malformed checkpoint')
        if not isinstance(r, dict) or r.get('source') != '2gis' or r.get('version') != 1 or not saved_settings_match(r.get('settings'),s): invalid()
        if r.get('reason') not in ('cancelled','process_restart','deadline','collection_budget','source_unavailable','coverage_limit'): invalid()
        if type(r.get('source_retryable')) is not bool: invalid()
        if r['reason'] == 'source_unavailable' and not r['source_retryable']: invalid()
        if r['reason'] != 'source_unavailable' and r['source_retryable']: invalid()
        for k in ('results','seen','pending','seeds','visited'):
            if not isinstance(r.get(k), list): invalid()
        for k in ('progress','rejection_counts'):
            if not isinstance(r.get(k), dict): invalid()
        p = r['progress']
        for k in ('fetched','discovered','reviewed','detailed','candidates','accepted','rejected','target'):
            if type(p.get(k)) is not int or p[k] < 0: invalid()
        if p['target'] != s['limit'] or p['accepted'] != len(r['results']) or p['accepted'] > s['limit'] or p['reviewed'] != p['accepted']+p['rejected']: invalid()
        if any(not isinstance(k,str) or not re.fullmatch(r'2gis:[0-9]+',k) for k in r['seen']) or len(set(r['seen'])) != len(r['seen']): invalid()
        if p['reviewed'] != len(r['seen']) or p['detailed'] != p['candidates'] or p['detailed'] > p['reviewed']: invalid()
        if seeds == [BASE+'/moscow/rubrics']:
            edges = r.get('catalog_edges')
            if not isinstance(edges, list): invalid()
            reachable = {seeds[0]}; unique = set()
            sources = r['visited'] + r['seeds'][:1]
            for edge in edges:
                if not isinstance(edge, list) or len(edge) != 2 or any(not isinstance(u, str) for u in edge): invalid()
                parent, url = edge
                if parent not in reachable or parent not in sources or not traversal_link_allowed(url, parent) or parent == url or tuple(edge) in unique: invalid()
                unique.add(tuple(edge)); reachable.add(url)
            frontier = r['seeds']+r['visited']
            if any(not isinstance(u, str) or u not in reachable for u in frontier): invalid()
            if len(set(frontier)) != len(frontier): invalid()
            if reachable != set(frontier): invalid()
        elif 'catalog_edges' in r or any(not search_url_allowed(u, seeds) for u in r['seeds']+r['visited']): invalid()
        keys = []
        for row in r['pending']+r['results']:
            if not isinstance(row, dict): invalid()
            ident = firm(row.get('maps_url'))
            if not ident or any(row.get(k) != ident[k] for k in ('key','source','firm_id','city_slug','maps_url')): invalid()
            keys.append(row['key'])
        if len(set(keys)) != len(keys) or {k['key'] for k in r['pending']} & set(r['seen']): invalid()
        if any(row['key'] not in r['seen'] for row in r['results']): invalid()
        if 'contact_prepared' in r:
            prepared = r['contact_prepared']
            if (not isinstance(prepared, list) or any(not isinstance(k, str) for k in prepared)
                    or len(set(prepared)) != len(prepared)
                    or not set(prepared) <= {row['key'] for row in r['results']}): invalid()
        for row in r['results']:
            if not isinstance(row.get('name'), str) or not isinstance(row.get('address'), str): invalid()
            for field in ('phones','emails','telegram','whatsapp','vk','categories','evidence','notes'):
                if not isinstance(row.get(field), list): invalid()
            for field in ('phones','emails','telegram','whatsapp','vk','categories','notes'):
                if any(not isinstance(v, str) for v in row[field]): invalid()
            for field in ('rating', 'reviews', 'ratings_count', 'branches_total'):
                value = row.get(field)
                if value is not None and (type(value) not in (int, float) or not 0 <= value <= (5 if field == 'rating' else 10**12)): invalid()
            if row.get('site') is not None and not m.safe_link(row['site']): invalid()
            if rejection(row, s) is not None: invalid()
        if p['discovered'] != len(r['seen'])+len(r['pending']): invalid()
        if any(type(v) is not int or v < 0 for v in r['rejection_counts'].values()) or sum(r['rejection_counts'].values()) != p['rejected']: invalid()
