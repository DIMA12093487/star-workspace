"""Bounded PUBLIC business-contact discovery. No implicit I/O or registration.

fetch(url) -> HTML string or {html, url, status, state}; state can be robots,
captcha, unavailable. The adapter MUST enforce public DNS on every connection
and redirect, robots policy, timeouts and byte limits BEFORE returning HTML.
This module validates URLs too, but cannot undo an unsafe adapter's HTTP request.
Search is optional: search(query, limit=N) -> iterable of URL strings or {url}.
Search snippets are NEVER evidence. No real Google search adapter is supplied.
"""
import re
import json
from itertools import islice
from urllib.parse import unquote


def _items(value):
    return value if isinstance(value, list) else [value] if value is not None else []


def _short(value):
    if not isinstance(value, str): return ''
    value = re.sub(r'https?://\S+|\S+@\S+|@[\w]+|\+?\d[\d ()-]{8,}\d', '', value)
    return re.sub(r'\s+', ' ', value).strip(' ·:-')[:100]


def _phone(value):
    if not isinstance(value, str) or not re.fullmatch(r'\+?[0-9 ()-]{10,25}', value): return ''
    digits = re.sub(r'\D', '', value)
    if not 10 <= len(digits) <= 15: return ''
    return '7'+digits[1:] if len(digits) == 11 and digits[0] == '8' else digits


def _matches(org, company, site):
    name = org.get('legalName') or org.get('name')
    names = [company.get('legal_name'), company.get('name')]
    if not isinstance(name, str) or name.casefold().strip() not in [n.casefold().strip() for n in names if isinstance(n, str)]: return False
    matched = False
    for field, source in (('inn', 'taxID'), ('ogrn', 'identifier')):
        expected, actual = company.get(field), org.get(source)
        if isinstance(actual, dict): actual = actual.get('value') if str(actual.get('propertyID', '')).casefold() in ('ogrn', 'огрн') else None
        if expected and not re.fullmatch(r'[0-9]{10}|[0-9]{12}' if field == 'inn' else r'[0-9]{13}|[0-9]{15}', str(expected)): return False
        if expected and actual:
            if str(expected) != str(actual): return False
            matched = True
    declared = safe_link(org.get('url'))
    return matched or bool(site and declared and _origin(declared) == _origin(site))
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, parse_qs
import ipaddress


def safe_link(value):
    """Syntactic public URL guard; fetch must additionally validate DNS/redirects."""
    if not isinstance(value, str) or len(value) > 2048 or re.search(r'[\x00-\x20\x7f\\\\]', value): return None
    try:
        u = urlsplit(value)
        host = u.hostname
        if u.scheme not in ('http', 'https') or not host or u.username or u.password or u.port not in (None, 80, 443): return None
        if host in ('localhost', 'localhost.localdomain') or host.endswith(('.local', '.localhost', '.internal')): return None
        try:
            if not ipaddress.ip_address(host).is_global: return None
        except ValueError:
            if re.fullmatch(r'(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*', host, re.I): return None
            if '.' not in host or not re.fullmatch(r'[A-Za-z0-9.-]+', host) or any(not label or label.startswith('-') or label.endswith('-') for label in host.split('.')): return None
        return value
    except ValueError:
        return None


def _joined(base, href):
    try: return safe_link(urljoin(base, href))
    except ValueError: return None


def valid_public_channel(value, channel):
    """Only explicit published destinations, never inferred registrations."""
    if not safe_link(value): return False
    u = urlsplit(value)
    host, path = u.hostname, u.path.strip('/')
    if channel == 'telegram':
        return host in ('t.me', 'telegram.me') and bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{3,31}', path)) and path.lower() not in ('share', 'proxy', 'socks', 'login', 'addstickers', 'addemoji', 'iv', 'joinchat')
    if channel == 'whatsapp':
        if host == 'wa.me': return bool(re.fullmatch(r'[1-9][0-9]{6,14}|message/[A-Za-z0-9_-]{6,}', path))
        return host in ('api.whatsapp.com', 'whatsapp.com') and path == 'send' and bool(re.fullmatch(r'\+?[1-9][0-9]{6,14}', parse_qs(u.query).get('phone', [''])[0]))
    if channel == 'vk':
        return host in ('vk.com', 'vk.ru') and bool(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{1,99}', path)) and not re.fullmatch(r'(?:wall|videos?|photos?|albums?|audios?|clips?|topic|market|product|app)-?\d+(?:_\d+)*', path, re.I) and path.lower() not in ('share.php', 'login', 'feed', 'away.php', 'im', 'join', 'video', 'wall', 'apps', 'settings')
    return False

RELEVANT = re.compile(r'(?:contacts?|contact[-_]us|about(?:[-_]us)?|about[-_]company|requisites|branches|контакты?|реквизиты?|о[ _-]компании|филиалы?|наши контакты)', re.I)


def _relevant(href, label):
    try:
        path = unquote(urlsplit(href).path)
    except ValueError:
        return False
    parts = [re.sub(r'\.(?:html?|php)$', '', p, flags=re.I) for p in path.split('/') if p]
    return any(RELEVANT.fullmatch(p) for p in parts) or bool(RELEVANT.fullmatch(label.strip()))


def _origin(url):
    u = urlsplit(url)
    return u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80)


class _Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.jsonld = [], []
        self.active, self.script = None, None
        self.ignore = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and (not self.ignore or self.ignore == ['head']) and attrs.get('type', '').lower() == 'application/ld+json': self.script = []
        if tag in ('script', 'style', 'template', 'head'):
            self.ignore.append(tag)
        if self.ignore:
            return
        if tag == 'a':
            self.active = [attrs.get('href') or '', []]

    def handle_data(self, data):
        if self.script is not None: self.script.append(data)
        if not self.ignore and self.active is not None:
            self.active[1].append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.script is not None:
            try:
                for node in _items(json.loads(''.join(self.script))):
                    if isinstance(node, dict): self.jsonld.extend(_items(node.get('@graph', node)))
            except (ValueError, RecursionError): pass
            self.script = None
        if self.ignore:
            if tag == self.ignore[-1]:
                self.ignore.pop()
            return
        if tag == 'a' and self.active is not None:
            self.links.append((self.active[0], ' '.join(self.active[1])))
            self.active = None


def discover_public_business_contacts(company, *, fetch, search=None, max_pages=4,
        max_search_queries=4, max_search_pages=4, max_contacts=40,
        max_html_chars=500_000, credible_business_hosts=(), check=None):
    """Additive contacts/stages/legal_status/limited; never mutate company.

    Contacts: channel,value,url,label,labels,source_url,provenance, optional
    person/role. TG/VK are untyped candidates, not personal-account proof.
    External source hosts MUST be curated by caller (not search metadata).
    Unsupported unstructured legal pages stay unknown. No phone registration.
    check() cancellation propagates. Merge additively, never alter send gates.
    """
    if not callable(fetch): raise ValueError('fetch must be callable')
    if search is not None and not callable(search): raise ValueError('search must be callable or None')
    for name, val, low, high in [('max_pages', max_pages, 1, 8), ('max_search_queries', max_search_queries, 0, 8), ('max_search_pages', max_search_pages, 0, 8), ('max_contacts', max_contacts, 1, 100), ('max_html_chars', max_html_chars, 1, 2_000_000)]:
        if type(val) is not int or not low <= val <= high: raise ValueError(name+' out of bounds')
    result = dict(contacts=[], stages=[], legal_status='unknown', limited=False)
    seen_contacts = {}
    site = safe_link(company.get('site'))
    trusted = set(credible_business_hosts)
    legal_company = dict(company)
    legal_ids = {'inn': set(), 'ogrn': set()}
    pending_people = []

    def finish():
        if result['legal_status'] == 'resolved':
            for args in pending_people: fields(*args)
        return result

    def add(channel, value, label, source, provenance, person='', role=''):
        if not isinstance(value, str): return
        value, url = value.strip(), value.strip()
        if channel == 'phone': key, url = _phone(value), 'tel:'+value
        elif channel == 'email':
            key = value.casefold() if re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}', value) else ''
            url = 'mailto:'+value
        else: key = safe_link(value) if valid_public_channel(value, channel) else ''
        if not key: return
        label = _short(label)
        identity = channel, key, person, role
        if identity in seen_contacts:
            c = seen_contacts[identity]
            if label and label not in c['labels'] and len(c['labels']) < 8: c['labels'].append(label)
            return
        if len(result['contacts']) >= max_contacts:
            result['limited'] = True
            return
        c = dict(channel=channel, value=value, url=url, label=label, labels=[label] if label else [], source_url=source, provenance=provenance)
        if person: c.update(person=_short(person), role=role)
        seen_contacts[identity] = c
        result['contacts'].append(c)

    def fields(node, url, provenance, person='', role=''):
        if not isinstance(node, dict): return
        label = node.get('contactType', '')
        for field, channel in [('telephone', 'phone'), ('email', 'email')]:
            for value in _items(node.get(field))[:20]: add(channel, value, label, url, provenance, person, role)
        for value in _items(node.get('sameAs'))[:20]:
            for channel in ('telegram', 'whatsapp', 'vk'): add(channel, value, label, url, provenance, person, role)

    def structured(doc, url, official):
        for org in doc.jsonld[:100]:
            if not isinstance(org, dict) or not (set(t for t in _items(org.get('@type')) if isinstance(t, str)) & {'Organization','LocalBusiness','Corporation','Store','MedicalOrganization'}): continue
            matched = _matches(org, company if official else legal_company, site)
            name = org.get('legalName') or org.get('name')
            named = isinstance(name, str) and name.strip().casefold() in [n.strip().casefold() for n in (company.get('name'), company.get('legal_name')) if isinstance(n, str)]
            if not matched and not (official and named): continue
            conflict = False
            for field, source in [('inn', 'taxID'), ('ogrn', 'identifier')]:
                expected, actual = company.get(field), org.get(source)
                if isinstance(actual, dict): actual = actual.get('value') if str(actual.get('propertyID', '')).casefold() in ('ogrn', 'огрн') else None
                if expected and (not re.fullmatch(r'[0-9]{10}|[0-9]{12}' if field == 'inn' else r'[0-9]{13}|[0-9]{15}', str(expected)) or actual and str(expected) != str(actual)): conflict = True
            if conflict: continue
            if matched:
                for field, source in [('inn', 'taxID'), ('ogrn', 'identifier')]:
                    value = org.get(source)
                    if isinstance(value, dict): value = value.get('value') if str(value.get('propertyID', '')).casefold() in ('ogrn', 'огрн') else None
                    if isinstance(value, str) and re.fullmatch(r'[0-9]{10}|[0-9]{12}' if field == 'inn' else r'[0-9]{13}|[0-9]{15}', value):
                        legal_ids[field].add(value)
                        if official: legal_company.setdefault(field, value)
                if any(len(values) > 1 for values in legal_ids.values()): result['legal_status'] = 'ambiguous'
                elif result['legal_status'] != 'ambiguous': result['legal_status'] = 'resolved'
            if not official and result['legal_status'] == 'ambiguous': continue
            fields(org, url, 'organization_jsonld')
            for cp in _items(org.get('contactPoint'))[:20]: fields(cp, url, 'contact_point_jsonld')
            if not matched: continue
            for field in ('founder', 'employee'):
                for person in _items(org.get(field))[:20]:
                    if not isinstance(person, dict) or person.get('@type') != 'Person': continue
                    role = 'founder' if field == 'founder' else 'director' if re.fullmatch(r'(general director|director|ceo|генеральный директор|директор)', str(person.get('jobTitle', '')), re.I) else ''
                    if not role or not isinstance(person.get('name'), str): continue
                    for cp in _items(person.get('contactPoint'))[:10]:
                        if isinstance(cp, dict) and re.fullmatch(r'business(?: contact| inquiries)?|corporate|делов(?:ой|ые контакты)|корпоративн(?:ый|ые контакты)', str(cp.get('contactType', '')).strip(), re.I) and len(pending_people) < max_contacts:
                            pending_people.append((cp, url, 'explicit_public_business_role', person['name'], role))

    def document(url, stage, official):
        if check: check()
        if not safe_link(url):
            result['stages'].append(dict(stage=stage, status='unsafe_url'))
            return None
        try: response = fetch(url)
        except Exception as exc:
            if type(exc).__name__ in ('Stopped', 'CancelledError'): raise
            status = 'captcha' if type(exc).__name__ == 'Blocked' else 'unavailable'
            result['stages'].append(dict(stage=stage, url=url, status=status))
            return None
        if isinstance(response, str): response = dict(html=response, url=url, status=200)
        status = 'unavailable'
        if isinstance(response, dict):
            state = response.get('state')
            if state in ('robots', 'captcha', 'unavailable'): status = state
            elif response.get('status', 200) == 200: status = 'ok'
        entry = dict(stage=stage, url=url, status=status)
        result['stages'].append(entry)
        if status != 'ok': return None
        final = safe_link(response.get('url', url))
        if not final or _origin(final) != _origin(url):
            entry['status'] = 'unsafe_redirect'
            return None
        html = response.get('html')
        if not isinstance(html, str) or len(html) > max_html_chars:
            entry['status'] = 'unavailable'
            return None
        if re.search(r'<title[^>]*>[^<]*(?:captcha|just a moment|access denied)|g-recaptcha|smartcaptcha', html, re.I):
            entry['status'] = 'captcha'
            return None
        doc = _Document()
        try: doc.feed(html)
        except (ValueError, RecursionError):
            entry['status'] = 'unavailable'
            return None
        structured(doc, final, official)
        if official:
            for href, label in doc.links:
                if href.lower().startswith('tel:'): add('phone', unquote(href[4:]), label, final, 'published_anchor')
                elif href.lower().startswith('mailto:'): add('email', unquote(href[7:].split('?', 1)[0]), label, final, 'published_anchor')
                else:
                    dest = _joined(final, href)
                    if dest:
                        for channel in ('telegram', 'whatsapp', 'vk'): add(channel, dest, label, final, 'published_anchor')
        return doc

    queue, visited = ([site] if site else []), set()
    if not site: result['stages'].append(dict(stage='website', status='unsafe_url' if company.get('site') else 'not_configured'))
    while queue and len(visited) < max_pages:
        url = queue.pop(0)
        visited.add(url)
        doc = document(url, 'website', True)
        if not doc: continue
        for href, label in doc.links:
            if not href or href.startswith('#') or not _relevant(href, label): continue
            dest = _joined(url, href)
            if dest and _origin(dest) == _origin(site):
                dest = dest.split('#', 1)[0]
                if dest not in visited and dest not in queue:
                    if len(queue) < max_pages: queue.append(dest)
                    else: result['limited'] = True
    if queue: result['limited'] = True
    if search is None:
        result['stages'].append(dict(stage='search', status='not_checked', reason='no_search_callback'))
        return finish()
    queries = []
    for value in _items(company.get('phones'))[:2]:
        if _phone(value): queries.append('"'+value+'" '+str(company.get('name', ''))[:120])
    for field in ('legal_address', 'inn', 'ogrn'):
        value = legal_company.get(field)
        if isinstance(value, str) and value: queries.append('"'+value[:200]+'" '+str(company.get('name', ''))[:120])
    if not queries or not max_search_queries or not max_search_pages:
        result['stages'].append(dict(stage='search', status='not_checked', reason='no_queries_or_disabled_budget'))
        return finish()
    searched = set()
    for query in queries[:max_search_queries]:
        if len(searched) >= max_search_pages:
            result['limited'] = True
            break
        if check: check()
        try:
            candidates = list(islice(iter(search(query, limit=max_search_pages)), max_search_pages))
            result['stages'].append(dict(stage='search', status='candidates' if candidates else 'no_candidates'))
        except Exception as exc:
            if type(exc).__name__ in ('Stopped', 'CancelledError'): raise
            result['stages'].append(dict(stage='search', status='unavailable'))
            continue
        for candidate in candidates:
            if len(searched) >= max_search_pages:
                result['limited'] = True
                break
            dest = safe_link(candidate.get('url') if isinstance(candidate, dict) else candidate)
            if not dest or urlsplit(dest).hostname not in trusted:
                result['stages'].append(dict(stage='search_candidate', status='unsafe_or_untrusted'))
                continue
            if dest in searched or dest in visited: continue
            searched.add(dest)
            document(dest, 'business_evidence', False)
    return finish()
