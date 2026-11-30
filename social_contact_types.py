"""Conservative, network-free public social identity classification.

classify_url(url), classify_page(url, html) return a type or ``unknown``.
typed_contacts(facts) returns affirmative arrays without modifying raw facts.
Only exact published URLs in facts telegram/vk arrays (including *_url and
*_urls aliases) can receive metadata. Telegram post and /s/ paths NEVER prove
channel identity without public preview evidence.

Integration: enrich_social_contacts(row, safe_fetch, cache=job_dict,
check=budget_and_cancel_check, unavailable=(Blocked, Unavailable, OSError,
ValueError)). Fetch accepts a canonical account URL, returns HTML or a dict
with html/url. Existing transport MUST enforce public DNS/redirects, max bytes
and timeout. Then message_contact_failure(row, settings) applies v2 requirements;
for v0/v1 without new flags, run the source's unchanged legacy policy instead.
canonical_url/normalize_url return safe normalized identity or None, while type
metadata remains indexed by the exact original published URL (not normalized).
"""
import re
import json
from html.parser import HTMLParser
from urllib.parse import urlsplit

TYPES=frozenset(('telegram','telegram_channel','telegram_group','telegram_bot','vk','vk_community','unknown'))
KEYS=('telegram','telegram_channel','telegram_bot','vk','vk_community')
_RESERVED_TG=frozenset(('share','proxy','socks','login','addstickers','addemoji','iv','joinchat','s','c','boost','addlist','confirmphone','setlanguage','invoice','giftcode','nft','contact'))
_RESERVED_VK=frozenset(('share.php','login','feed','away.php','im','join','video','wall','apps','settings','search','groups','friends','photos','clips','market','services','help','support','restore'))

def _destination(url):
    if not isinstance(url,str) or len(url)>2048 or re.search(r'[\x00-\x20\x7f\\%]',url): return None
    try:
        u=urlsplit(url)
        if u.scheme not in ('http','https') or u.username is not None or u.password is not None or u.port is not None or u.query or u.fragment: return None
        host=(u.hostname or '').lower()
        if host in ('t.me','telegram.me'): family='telegram'
        elif host in ('vk.com','www.vk.com','m.vk.com','vk.ru','www.vk.ru','m.vk.ru','vk.me'): family='vk'
        else: return None
        if '//' in u.path: return None
        path=u.path.strip('/')
        if family=='telegram':
            parts=path.split('/')
            if parts[0]=='s': parts=parts[1:]
            if not parts or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{3,31}',parts[0]) or parts[0].lower() in _RESERVED_TG: return None
            if len(parts)>2 or (len(parts)==2 and not re.fullmatch(r'[1-9][0-9]*',parts[1])): return None
        else:
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{1,99}|-[1-9][0-9]*',path) or path.lower() in _RESERVED_VK: return None
            if re.match(r'^(?:wall|video|videos|photo|photos|album|albums|audio|audios|clip|clips|topic|market|product|app|podcast)-?\d',path,re.I): return None
        return family,host,path
    except (ValueError,TypeError): return None

def is_vk_message_endpoint(url):
    """A published compose link is not permission to open private messaging."""
    if not isinstance(url,str) or len(url)>2048 or re.search(r'[\x00-\x20\x7f\\%]',url):return False
    try:
        u=urlsplit(url)
        return bool(u.scheme in ('http','https') and u.hostname in ('vk.com','www.vk.com','m.vk.com','vk.ru','www.vk.ru','m.vk.ru')
            and u.username is None and u.password is None and u.port is None and not u.query and not u.fragment
            and re.fullmatch(r'/write-?[1-9][0-9]*/?',u.path,re.I))
    except ValueError:return False


def is_vk_podcast_item(url):
    """Literal content-item proof only; never rewrite it into an owner identity."""
    if not isinstance(url,str) or len(url)>2048 or re.search(r'[\x00-\x20\x7f\\%]',url):return False
    try:
        u=urlsplit(url)
        return bool(u.scheme in ('http','https') and u.hostname in ('vk.com','www.vk.com','m.vk.com','vk.ru','www.vk.ru','m.vk.ru')
            and u.username is None and u.password is None and u.port is None and not u.query and not u.fragment
            and re.fullmatch(r'/podcast-?[1-9][0-9]*_[1-9][0-9]*/?',u.path,re.I))
    except ValueError:return False


class _Preview(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]; self.extra=[]; self.actions=[]; self.json=[]; self.canonical=[]; self.scripts=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        ignored=any(x[1] for x in self.stack)
        hidden=tag in ('script','style','template') or 'hidden' in attrs or attrs.get('aria-hidden')=='true'
        classes=set((attrs.get('class') or '').split())
        capture=None
        if not ignored:
            if tag=='script' and attrs.get('type','').lower()=='application/ld+json': capture=('json',[])
            elif tag=='script' and not attrs.get('src') and attrs.get('type','').lower() in ('','text/javascript','application/javascript'): capture=('scripts',[])
            elif not hidden:
                if 'tgme_page_extra' in classes: capture=('extra',[])
                elif classes & {'tgme_action_button_new','tgme_action_button'}: capture=('actions',[])
                if tag=='link' and 'canonical' in attrs.get('rel','').lower().split(): self.canonical.append(attrs.get('href'))
        if tag not in ('link','meta','br','img','hr','input','source','wbr','area','base','embed','param','track','col'):
            self.stack.append((tag,ignored or hidden,capture))
    def handle_data(self,data):
        for tag,hidden,capture in self.stack:
            if capture and (capture[0] in ('json','scripts') or not any(x[1] for x in self.stack)): capture[1].append(data)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                for _,_,capture in self.stack[i:]:
                    if capture: getattr(self,capture[0]).append(' '.join(capture[1]))
                del self.stack[i:]
                break

def _vk_primary(url, scripts):
    """Decode only VK's primary SSR prefetch assignment, never arbitrary nodes.

    Anonymous VK GET emits Object.assign(window.cur || {}, {apiPrefetchCache}).
    Require exact screen-name resolution AND matching getById/users.get record.
    No JS evaluation, API calls, names, navigation or nested author inference.
    """
    name=_destination(url)[2].lower()
    identities=set()
    for script in scripts:
        for match in re.finditer(r'Object\.assign\(window\.cur\s*\|\|\s*\{\},\s*',script):
            try: data,end=json.JSONDecoder().raw_decode(script,match.end())
            except (ValueError,RecursionError): continue
            if not script[end:].lstrip().startswith(')') or not isinstance(data,dict): continue
            entries=data.get('apiPrefetchCache')
            if not isinstance(entries,list) or not entries or len(entries)>200: continue
            first=entries[0]
            if not isinstance(first,dict) or first.get('method')!='utils.resolveScreenName' or first.get('error') is not None: continue
            request=first.get('request'); resolved=first.get('response')
            if not isinstance(request,dict) or not isinstance(resolved,dict): continue
            if not isinstance(request.get('screen_name'),str) or request['screen_name'].lower()!=name: continue
            ident=resolved.get('object_id'); typ=resolved.get('type')
            if type(ident) is not int or ident<=0 or typ not in ('group','user'): continue
            method,key=('groups.getById','group_ids') if typ=='group' else ('users.get','user_ids')
            valid=False
            for entry in entries[1:]:
                if not isinstance(entry,dict) or entry.get('method')!=method or entry.get('error') is not None: continue
                req=entry.get('request'); response=entry.get('response')
                if not isinstance(req,dict) or str(req.get(key))!=str(ident): continue
                records=response.get('groups') if isinstance(response,dict) and typ=='group' else response
                if not isinstance(records,list) or len(records)!=1: continue
                node=records[0]
                if not isinstance(node,dict) or type(node.get('id')) is not int or node['id']!=ident: continue
                if str(node.get('screen_name','')).lower()!=name: continue
                if typ=='group' and node.get('type') not in ('group','page','event'): continue
                valid=True
            identities.add((ident,'vk_community' if typ=='group' else 'vk') if valid else (ident,'unknown'))
    return identities


def classify_page(url,html):
    """Read public preview structure, not title/subscriber prose heuristics.

    No network. Caller supplies a bounded, safely fetched public response. VK
    JSON-LD identity must bind its url/@id to this exact URL. A canonical alone
    cannot bind a vanity; primary SSR resolves and confirms the exact identity.
    Conflicting page/URL evidence always stays unknown.
    """
    d=_destination(url)
    if not d or not isinstance(html,str) or len(html)>8_000_000: return 'unknown'
    if classify_url(url)=='telegram_bot': return 'telegram_bot'
    parser=_Preview()
    try: parser.feed(html); parser.close()
    except (ValueError,RecursionError): return 'unknown'
    proof=set()
    direct=classify_url(url)
    if direct!='unknown': proof.add(direct)
    if d[0]=='telegram':
        extra=' '.join(parser.extra).lower()
        actions={' '.join(x.lower().split()) for x in parser.actions}
        if re.search(r'\b[\d ,.]+\s+subscribers\b',extra) and 'view in telegram' in actions: proof.add('telegram_channel')
        if re.search(r'\b[\d ,.]+\s+members\b',extra) and 'view in telegram' in actions: proof.add('telegram_group')
        if 'send message' in actions: proof.add('telegram')
        if 'start bot' in actions: proof.add('telegram_bot')
        if 'monthly users' in extra and actions & {'launch','launch app','start bot'}: proof.add('telegram_bot')
        if 'monthly users' in extra and 'telegram' in proof: return 'unknown'
        # Membership/subscription evidence must not be recast as a person.
        if ('subscribers' in extra or 'members' in extra) and proof & {'telegram','telegram_bot'}: return 'unknown'
    else:
        primary=_vk_primary(url,parser.scripts)
        if len(primary)>1: return 'unknown'
        for ident,kind in primary: proof.add(kind)
        for canonical in parser.canonical:
            target=_destination(canonical)
            if target and target[0]=='vk':
                kind=classify_url(canonical)
                if kind!='unknown' and primary:
                    ident,primary_kind=next(iter(primary))
                    number=re.search(r'[1-9][0-9]*$',target[2])
                    if kind!=primary_kind or not number or int(number[0])!=ident: return 'unknown'
        for raw in parser.json:
            try: data=json.loads(raw)
            except (ValueError,TypeError): continue
            nodes=data if isinstance(data,list) else [data]
            for node in nodes:
                if not isinstance(node,dict): continue
                # Do not classify the publisher/author of unrelated page content.
                if node.get('url')!=url and node.get('@id')!=url: continue
                types=node.get('@type',[])
                if isinstance(types,str): types=[types]
                if not isinstance(types,list): continue
                for typ in types:
                    if typ in ('Person','User'): proof.add('vk')
                    elif typ in ('Group','Organization'): proof.add('vk_community')
        # A canonical is not affirmative proof, but incompatible numeric evidence
        # still vetoes JSON-LD; do not silently discard a declared disagreement.
        for canonical in parser.canonical:
            kind=classify_url(canonical)
            if kind in ('vk','vk_community') and proof and kind not in proof: return 'unknown'
    return next(iter(proof)) if len(proof)==1 else 'unknown'


def canonical_url(url):
    """Return safe account identity URL or None; never rewrite published arrays."""
    d=_destination(url)
    if not d: return None
    family,host,path=d
    if family=='telegram':
        parts=path.split('/')
        name=parts[1] if parts[0]=='s' else parts[0]
        return 'https://t.me/'+name.lower()
    return 'https://'+('vk.me' if host=='vk.me' else 'vk.com')+'/'+path.lower()

normalize_url=canonical_url

def _published(facts,family):
    result=[]
    for key in (family,family+'_urls',family+'_url'):
        values=facts.get(key,[])
        if isinstance(values,str): values=[values]
        if not isinstance(values,list): continue
        for value in values:
            if isinstance(value,str) and value not in result: result.append(value)
    return result

def message_contact_failure(row,s):
    """Shared v2 messaging/phone predicate; None or stable rejection code.

    For v0/v1 with new flags false this helper leaves legacy policy to caller.
    Call the existing legacy predicate instead in that case.
    """
    if s.get('contact_filters_version',0)<2:
        return 'message_required' if s.get('telegram_channel_required') or s.get('vk_community_required') or s.get('telegram_bot_required') else None
    if s.get('phone_required') and not row.get('phones'): return 'phone_required'
    contacts=row|typed_contacts(row)
    selected=[bool(contacts.get(field)) for flag,field in (('telegram_required','telegram'),('telegram_channel_required','telegram_channel'),('telegram_bot_required','telegram_bot'),('whatsapp_required','whatsapp'),('vk_required','vk'),('vk_community_required','vk_community'),('email_required','emails')) if s.get(flag)]
    return 'message_required' if selected and not (all(selected) if s.get('message_match')=='all' else any(selected)) else None

def enrich_social_contacts(facts,fetch,cache=None,*,max_urls=20,check=None,cancelled=None,unavailable=(OSError,ValueError)):
    """Mutate only facts['social_contact_types']; preserve original URL arrays.

    Integration for any reader: call only in v2, supply existing SSRF-safe,
    redirect-validated, byte/time-bounded ``fetch(url)->str`` and a dict owned by
    this job. ``check`` is cancellation/budget checking before each preview.
    Pass source transport's blocked/unavailable exception classes in unavailable;
    those become cached unknown, never source-wide blocks. Cancellation is not
    caught. At most 20 destinations/card (caller may lower), 2000 cached/job.
    No global cache, auth/session access, retries, or network implementation.
    """
    cache={} if cache is None else cache
    limit=min(20,max(0,max_urls))
    facts.update(project_bot_suffix(facts))
    metadata=facts.get('social_contact_types',{})
    metadata=dict(metadata) if isinstance(metadata,dict) else {}
    urls=[]
    for family in ('telegram','vk'):
        raw=_published(facts,family)
        for url in raw:
            d=_destination(url)
            if d and d[0]==family and url not in urls: urls.append(url)
    for index,url in enumerate(urls):
        identity=canonical_url(url)
        direct=classify_url(url)
        if _type_locked(facts,url): continue
        if url in metadata:
            old=metadata[url]
            if not isinstance(old,str) or old not in TYPES or (old!='unknown' and not old.startswith(_destination(url)[0])) or (direct!='unknown' and old!=direct): metadata[url]='unknown'
            continue
        if direct!='unknown': kind=direct
        elif identity in cache: kind=cache[identity]
        elif index<limit and len(cache)<2000:
            if check: check()
            if cancelled is not None and (cancelled() if callable(cancelled) else cancelled.is_set()): break
            try:
                response=fetch(identity)
                if isinstance(response,dict):
                    final=response.get('url',identity)
                    html=response.get('html','')
                    kind=classify_page(final,html) if canonical_url(final)==identity else 'unknown'
                else: kind=classify_page(identity,response)
            except unavailable: kind='unknown'
            cache[identity]=kind
        else: kind='unknown'
        metadata[url]=kind
    facts['social_contact_types']=metadata
    return facts


def typed_contacts(facts):
    """Return affirmative lists; unknown, malformed or conflicting proof denies.

    Map keys must match the published URL exactly. Explicit unknown overrides URL
    fallback except for the requested validated Telegram bot suffix policy.
    Manual locks retain their declared type; numeric VK URL proof is unchanged.
    """
    out={k:[] for k in KEYS}
    if not isinstance(facts,dict): return out
    facts=project_bot_suffix(facts)
    metadata=facts.get('social_contact_types',{})
    if not isinstance(metadata,dict): metadata={}
    identities={}
    for family in ('telegram','vk'):
        for url in _published(facts,family):
            identity=canonical_url(url)
            if identity and url in metadata:
                kind=metadata[url]
                valid=isinstance(kind,str) and kind in TYPES and (kind=='unknown' or kind.startswith(family))
                identities.setdefault(identity,set()).add(kind if valid else 'unknown')
    for family in ('telegram','vk'):
        urls=_published(facts,family)
        for url in urls:
            d=_destination(url)
            if not d or d[0]!=family: continue
            if len(identities.get(canonical_url(url),()))>1: continue
            explicit=classify_url(url)
            if explicit=='telegram_bot' and _type_locked(facts,url): explicit='unknown'
            kind=metadata.get(url,explicit)
            if not isinstance(kind,str) or kind not in TYPES or (kind!='unknown' and not kind.startswith(family)): continue
            if explicit!='unknown' and explicit!=kind: continue
            if kind in out and url not in out[kind]: out[kind].append(url)
    return out


def classify_url(url):
    d=_destination(url)
    if not d: return 'unknown'
    family,host,path=d
    if family=='telegram':
        parts=path.split('/')
        name=parts[1] if parts[0]=='s' else parts[0]
        if name.lower().endswith('bot'): return 'telegram_bot'
    if family=='vk':
        if re.fullmatch(r'id[1-9][0-9]*',path): return 'vk'
        if re.fullmatch(r'(?:club|public|event)[1-9][0-9]*',path) or (host=='vk.me' and re.fullmatch(r'-[1-9][0-9]*',path)): return 'vk_community'
    return 'unknown'


def _type_locked(facts, url):
    # One shared interpretation for enrichment, projections and filters.
    from social_contact_overlay import _type_locked as locked
    return locked(facts,url)


def project_bot_suffix(facts):
    """Detached, network-free policy for saved originals; manual proof wins."""
    from copy import deepcopy
    result=deepcopy(facts)
    if not isinstance(result,dict): return result
    for url in _published(result,'telegram'):
        if classify_url(url)!='telegram_bot' or _type_locked(result,url): continue
        metadata=result.get('social_contact_types')
        if not isinstance(metadata,dict):
            metadata={}; result['social_contact_types']=metadata
        metadata[url]='telegram_bot'
    return result
