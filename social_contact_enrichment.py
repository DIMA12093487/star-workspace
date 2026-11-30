"""Bounded public contact extraction. No transport, browser, auth or global state.

Fetch injection MUST use the existing SSRF/redirect/DNS/size guarded transport.
The parser accepts already expanded public contact HTML, including hidden contact
blocks; scripts, templates and unrelated feeds never supply contacts.
"""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit, urljoin, parse_qs
from social_contact_types import canonical_url, classify_page, classify_url

_MAX_HTML = 8_000_000
_EMAIL = re.compile(r'(?<![\w.+-])[A-Za-z0-9.!#$&*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
_MENTION = re.compile(r'(?<![\w@])@([A-Za-z][A-Za-z0-9_]{3,31})\b')
_PHONE = re.compile(r'(?<!\w)\+?\d[\d ()-]{7,24}\d(?!\w)')
_VOID = {'br','hr','img','meta','link','input','source','wbr','area','base','embed','param','track','col'}

class _Node:
    def __init__(self, tag='', attrs=None, parent=None):
        self.tag, self.attrs, self.parent = tag, attrs or {}, parent
        self.children = []
    def text(self):
        if self.tag in ('script','style','template','head'): return ''
        text = ''.join(c.text() if isinstance(c, _Node) else c for c in self.children)
        return ' ' + text + ' ' if self.tag in ('div','p','section','li','br','h1','h2','h3','h4') else text
    def walk(self):
        if self.tag in ('script','style','template','head'): return
        yield self
        for child in self.children:
            if isinstance(child, _Node): yield from child.walk()
    @property
    def classes(self):
        return set((self.attrs.get('class') or '').split())

class _Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node()
        self.stack = [self.root]
    def handle_starttag(self, tag, attrs):
        node = _Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID: self.stack.append(node)
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID: self.handle_endtag(tag)
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break
    def handle_data(self, data):
        if not any(n.tag in ('script','style','template','head') for n in self.stack):
            self.stack[-1].children.append(data)

def _clean(text):
    return ' '.join(text.split())[:300]

def _endpoint(value, source):
    if not isinstance(value, str) or re.search(r'[\x00-\x20\x7f\\]', value): return None
    if value.startswith('/'):
        value = urljoin(source, value)
    identity = canonical_url(value)
    if identity:
        return ('telegram' if urlsplit(identity).hostname == 't.me' else 'vk', identity)
    if value.lower().startswith('mailto:'):
        email = value[7:]
        if _EMAIL.fullmatch(email): return 'email', 'mailto:' + email
    if value.lower().startswith('tel:'):
        phone = value[4:]
        digits = re.sub(r'\D', '', phone)
        if re.fullmatch(r'\+?[\d()-]+', phone) and 8 <= len(digits) <= 15:
            return 'phone', 'tel:' + ('+' if phone.startswith('+') else '') + digits
    try:
        u = urlsplit(value)
        if u.scheme != 'https' or u.username or u.password or u.port or u.fragment: return None
        host = (u.hostname or '').lower()
        if host == 'wa.me' and re.fullmatch(r'/[1-9][0-9]{7,14}/?', u.path) and not u.query:
            return 'whatsapp', 'https://wa.me/' + u.path.strip('/')
        if host == 'wa.me' and re.fullmatch(r'/message/[A-Za-z0-9_-]{6,100}/?', u.path) and not u.query:
            return 'whatsapp', value
        if host in ('api.whatsapp.com','whatsapp.com','www.whatsapp.com') and u.path == '/send':
            query = parse_qs(u.query, max_num_fields=10)
            phones = query.get('phone', [])
            if len(phones) == 1 and re.fullmatch(r'\+?[1-9][0-9]{7,14}', phones[0]): return 'whatsapp', value
    except ValueError: pass
    return None

def _ancestor(node, predicate):
    node = node.parent
    while node is not None:
        if predicate(node): return True
        node = node.parent
    return False


def _contact_section(node):
    if 'group_contacts' in node.classes: return True
    if node.tag not in ('section','div','dialog') or not (node.tag in ('section','dialog') or node.attrs.get('role') in ('dialog','region')): return False
    label = node.attrs.get('aria-label', '')
    headings = [c.text() for c in node.children if isinstance(c, _Node) and (c.tag in ('h1','h2','h3','h4') or c.attrs.get('role') == 'heading')]
    return any(re.fullmatch(r'\s*(?:контакты|contacts)(?:\s*\(?\d+\)?)?\s*', text, re.I) for text in [label] + headings)


def _scoped_modern_body(node):
    """Recognize only direct scopes in the bounded public-HTML export wrapper."""
    body = node.parent
    if body is None or body.tag != 'body' or body.parent is None or body.parent.tag != 'html': return False
    children = [n for n in body.children if isinstance(n, _Node)]
    if not any(n.tag == 'title' for n in children): return False
    if not any(n.tag == 'button' and n.attrs.get('data-testid') == 'group-info-more-info' for n in children): return False
    allowed = {'community-info-status', 'community-info-description', 'community-info-phone',
               'group-info-description', 'group-info-site',
               'community-info-email', 'community-info-screen-name', 'community-info-links',
               'community-info-contacts'}
    return all(n.tag == 'title' or
               n.tag == 'button' and n.attrs.get('data-testid') == 'group-info-more-info' or
               n.attrs.get('data-testid') in allowed or _contact_section(n)
               for n in children)


def _page_kind(identity, html):
    if getattr(html,'public_identity_kind',None)=='vk':return 'vk'
    kind = classify_page(identity, html)
    if not identity.startswith('https://vk.') or not html: return kind
    doc = _Document()
    try:
        doc.feed(html); doc.close()
        structural = any(n.attrs.get('data-testid') == 'group-info-more-info' and n.tag == 'button' or
                         n.attrs.get('data-testid') == 'community-info-modal' and n.attrs.get('role') == 'dialog'
                         for n in doc.root.walk())
    except (ValueError, RecursionError): return kind
    if structural:
        if kind not in ('unknown','vk_community') or classify_url(identity) == 'vk': return 'unknown'
        return 'vk_community'
    return kind


def contact_identity(channel, value):
    """Comparison-only key; never repair or overwrite an original endpoint."""
    if channel == 'phone':
        digits = re.sub(r'\D', '', value.removeprefix('tel:'))
        if len(digits) == 11 and digits.startswith('8'): digits = '7' + digits[1:]
        return digits
    if channel == 'email': return value.removeprefix('mailto:').lower()
    return canonical_url(value) or value


def _visible_lines(node):
    def render(n):
        if isinstance(n, str): return n
        if n.tag in ('script','style','template','head'): return ''
        if n.tag == 'br': return '\n'
        text = ''.join(render(c) for c in n.children)
        return '\n' + text + '\n' if n.tag in ('div','p','section','li') else text
    return [' '.join(line.split()) for line in render(node).splitlines() if line.strip()]


def _short_contact_label(text):
    text = _EMAIL.sub('', text)
    text = _PHONE.sub('', text)
    text = _MENTION.sub('', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'(?i)\s*(?:вед[её]тся\s+)?по\s+адресу\s*:?\s*$', '', text)
    text = _clean(text).strip(' \t:;,.—–-|·📌💬☎📞✉️')
    if re.fullmatch(r'(?:Телефон|Телефоны|Почта|Email|E-mail|Контакты|Закрыть)', text, re.I): return ''
    # A long prose paragraph is not a contact description. No automatic
    # summarization/guessed role: retain a short published phrase or nothing.
    return text if len(text) <= 140 else ''


def _line_endpoints(line):
    endpoints = []
    for email in _EMAIL.findall(line): endpoints.append('mailto:' + email)
    for name in _MENTION.findall(line): endpoints.append('https://t.me/' + name)
    for match in _PHONE.finditer(line):
        prefix = line[:match.start()].rstrip()
        if re.search(r'(?:№|ИНН|ОГРН|ОГРНИП|регистрац\w*\s*(?:номер)?)\s*:?\s*$', prefix, re.I): continue
        endpoints.append('tel:' + re.sub(r'[ ()-]', '', match.group()))
    return endpoints


def extract_public_social_contacts(url, html):
    """Return exact channel/url/label/source_url dictionaries from contact scopes."""
    source = canonical_url(url)
    if not source or not isinstance(html, str) or len(html) > _MAX_HTML: return []
    doc = _Document()
    try: doc.feed(html); doc.close()
    except (ValueError, RecursionError): return []
    details = []
    def emit(value, label):
        endpoint = _endpoint(value, source)
        if not endpoint or endpoint[1] == source: return
        channel, target = endpoint
        detail = dict(channel=channel, url=target, label=_clean(label), source_url=url)
        same = [d for d in details if d['channel'] == channel and contact_identity(channel,d['url']) == contact_identity(channel,target)]
        if any(d['label'] == detail['label'] for d in same): return
        if not detail['label'] and same: return
        if detail['label']:
            details[:] = [d for d in details if d not in same or d['label']]
        details.append(detail)
    try:
        scopes = []
        for node in doc.root.walk():
            if urlsplit(source).hostname == 't.me':
                if 'tgme_page_description' in node.classes: scopes.append(node)
            elif 'group_contact' in node.classes:
                scopes.append(node)
            elif _contact_section(node):
                rows = [n for n in node.walk() if n is not node and
                        (n.classes & {'group_contact','people_row'} or n.attrs.get('role') == 'listitem')]
                if rows: scopes.extend(rows)
                else: scopes.append(node)
            elif node.attrs.get('data-testid') in {'community-info-description','community-info-phone','community-info-email','group-info-description','group-info-site'} and (
                    _ancestor(node, lambda n: n.attrs.get('data-testid') == 'community-info-modal' and n.attrs.get('role') == 'dialog') or
                    _scoped_modern_body(node)):
                scopes.append(node)
            elif node.classes & {'group_description','group_info_description','group_info_about','group_about'}:
                scopes.append(node)
        for scope in scopes:
            lines = _visible_lines(scope)
            is_row = scope.attrs.get('role') == 'listitem' or bool(scope.classes & {'group_contact','people_row'})
            row_parts = [_short_contact_label(line) for line in lines]
            row_label = ' · '.join(dict.fromkeys(p for p in row_parts if p)) if is_row else ''
            anchors = [(n.attrs.get('href',''), _clean(n.text())) for n in scope.walk() if n.tag == 'a']
            for index, line in enumerate(lines):
                values = []
                for value, text in anchors:
                    if text and text in line:
                        if re.search(r'№\s*'+re.escape(text),line): continue
                        values.append(value)
                values.extend(_line_endpoints(line))
                label = row_label if is_row else _short_contact_label(line)
                if not is_row and not label and index:
                    previous = lines[index-1]
                    if not _line_endpoints(previous) and (previous.endswith(':') or re.match(r'(?i)^(?:по |для |заказы|реклам|обратная|сотруд|запис|круглосуточ|при[её]м|менеджер|поддержк)',previous)):
                        label = _short_contact_label(previous)
                for value in values: emit(value, label)
    except RecursionError: return []
    return details


def enrich_public_social_contacts(facts, fetch, cache=None, *, check=None,
                                  cancelled=None, unavailable=(OSError, ValueError),
                                  max_urls=20):
    """Append observed endpoints; classify originals and one hop of contacts.

    Max 20 unique fetches/card, 2000 page entries/job. Cache stores HTML, details
    and type together (separate namespace from classification-only caches).
    Newly discovered pages are classified but NEVER recursively traversed.
    ``check`` exceptions and cancellation exceptions propagate unchanged.
    """
    cache = {} if cache is None else cache
    limit = min(20, max(0, int(max_urls)))
    metadata = facts.get('social_contact_types')
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    existing = facts.get('public_contact_details')
    details = list(existing) if isinstance(existing, list) else []
    originals = []
    for family in ('telegram', 'vk'):
        for key in (family, family + '_urls', family + '_url'):
            values = facts.get(key, [])
            if isinstance(values, str): values = [values]
            if not isinstance(values, list): continue
            for raw in values:
                identity = canonical_url(raw)
                if identity and ('telegram' if urlsplit(identity).hostname == 't.me' else 'vk') == family and raw not in originals:
                    originals.append(raw)
    fetched = set()
    def stopped():
        return cancelled is not None and (cancelled() if callable(cancelled) else cancelled.is_set())
    def page(raw):
        identity = canonical_url(raw)
        key = ('public_social_contacts', identity)
        if check: check()
        if stopped(): return None
        # Numeric VK personal identity already proves its type; do not crawl
        # personal profile pages to enrich a company's public contact blocks.
        if classify_url(identity) == 'vk':
            return dict(html='', details=[], kind='vk')
        entry = cache.get(key)
        if isinstance(entry, dict) and all(k in entry for k in ('html','details','kind')): return entry
        if len(fetched) >= limit or len(cache) >= 2000: return None
        fetched.add(identity)
        html = ''
        try:
            response = fetch(identity)
            if isinstance(response, dict):
                if canonical_url(response.get('url', identity)) == identity: html = response.get('html', '')
            else: html = response
        except unavailable: pass
        if not isinstance(html, str) or len(html) > _MAX_HTML: html = ''
        entry = dict(html=html, details=extract_public_social_contacts(identity, html),
                     kind=_page_kind(identity, html))
        if getattr(html,'error',None):entry.update(status='partial',error=html.error)
        if getattr(html,'applicability_reason',None):entry.update(status='not_applicable',reason=html.applicability_reason)
        cache[key] = entry
        return entry
    def classify(raw, entry):
        # URL proof and public preview are the only affirmative evidence.
        from social_contact_types import _type_locked
        if _type_locked(facts,raw): return
        direct=classify_url(raw)
        metadata[raw] = direct if direct=='telegram_bot' else entry['kind'] if entry else direct
    discovered = []
    for raw in originals:
        if stopped(): break
        entry = page(raw)
        classify(raw, entry)
        if not entry: continue
        for detail in entry['details']:
            detail = dict(detail, source_url=raw)
            if detail not in details: details.append(detail)
            field = {'email':'emails','phone':'phones'}.get(detail['channel'], detail['channel'])
            value = detail['url']
            if field == 'emails': value = value[7:]
            if field == 'phones': value = value[4:]
            if field not in facts: facts[field] = []
            if isinstance(facts[field], list) and not any(contact_identity(detail['channel'],old) == contact_identity(detail['channel'],value) for old in facts[field] if isinstance(old,str)):
                facts[field].append(value)
            if field in ('telegram','vk') and value not in originals and value not in discovered: discovered.append(value)
    for raw in discovered:
        if stopped(): break
        classify(raw, page(raw))
    facts['social_contact_types'] = metadata
    facts['public_contact_details'] = details
    return facts
