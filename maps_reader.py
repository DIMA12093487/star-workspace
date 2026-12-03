"""Independent public Yandex Maps parser. No messaging or spreadsheet writes."""
import importlib.util
import math
import re
import copy
from pathlib import Path

_pipeline_candidates=[Path('C:/Users/coolf/tguserbot/lead_search_pipeline.py'),Path(__file__).resolve().parent/'vendor'/'lead_search_pipeline.py']
_pipeline_path=next((c for c in _pipeline_candidates if c.exists()),None)
if _pipeline_path is None:
    raise RuntimeError('lead_search_pipeline.py не найден: ни C:/Users/coolf/tguserbot/, ни vendor/ в проекте')
_spec=importlib.util.spec_from_file_location('public_maps_helpers',str(_pipeline_path))
p=importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)
from page_validation import assert_public_page
from rating_verification import needs_verification, detail_metrics as _verified_detail_metrics
from moscow_scope import is_in_scope
from social_contact_types import canonical_url, message_contact_failure
from social_contact_enrichment import enrich_public_social_contacts

def detail_metrics(objects, org_id):
    """Keep an explicit review count even when SSR withholds the rating.

    Business-hours closure is not business closure. Some public cards return
    ratingValue=0 alongside a positive reviewCount; the strict pair verifier
    correctly refuses that rating but must not erase the independent count.
    Keep its unverified status, so strict search qualification stays fail-closed.
    """
    objects=list(objects)
    metrics=_verified_detail_metrics(objects,org_id)
    if metrics['status']!='unverified': return metrics
    counts=set(); explicit_zero=False
    for obj in objects:
        ids=[str(obj[k]) for k in ('id','businessId') if obj.get(k) is not None]
        if not ids or any(value!=str(org_id) for value in ids): continue
        rd=obj.get('ratingData')
        count=rd.get('reviewCount') if isinstance(rd,dict) else None
        # An explicit zero count is displayable, not proof of a verified rating.
        if type(count) is int and count==0: explicit_zero=True
        if type(count) is int and count>0: counts.add(count)
    if len(counts)==1: metrics['reviews']=counts.pop()
    elif not counts and explicit_zero: metrics['reviews']=0
    return metrics


def discovery_sources(root, niches, city, include_moscow_region=False):
    geographies=[city]
    if include_moscow_region is True and p.norm(city)=='москва': geographies.append('Московская область')
    return [(root+'search/'+quote((niche or 'организации')+' '+geo,safe='')+'/',None,niche) for geo in geographies for niche in niches]

def scoped_network(rows, chain_id, city, include_moscow_region=False):
    rows=[r for r in rows if is_in_scope(r.get('address'),city,include_moscow_region)]
    return p.verify_network(rows,chain_id,city,'region' if include_moscow_region and p.norm(city)=='москва' else 'city',True)

p.assert_page=lambda text:assert_public_page(text,p.Blocked)
from ssr_decoder import objects as ssr_objects
p.objects=ssr_objects
DEFAULTS=dict(rating_enabled=True,reviews_enabled=True,branches_enabled=True,site_enabled=True,limit=10,site_mode='any',hide_networks=False,rating_min=0,rating_max=5,branches_min=1,reviews_min=0,reviews_max_enabled=False,reviews_max=20,weak_match='all',include_unrated=False,phone_required=False,telegram_required=False,whatsapp_required=False,email_required=False,until_target=False,budget_seconds=180,discovery_passes=1,smart_search=False)
DEFAULTS['include_moscow_region']=False
DEFAULTS['finish_target']=False
DEFAULTS['ranges_mode']=False
DEFAULTS['branches_max']=None
DEFAULTS.update(contact_filters_version=0,vk_required=False,message_match='any',telegram_channel_required=False,vk_community_required=False,telegram_bot_required=False)
def effective_queries(settings):
    """One empty internal sentinel means category-unrestricted organization search.

    Preserve [] in saved settings; never expand editorial UI suggestions.
    """
    return list(settings.get('queries',[settings.get('query','')]) or [''])

def validate_settings(raw):
    if not isinstance(raw,dict) or set(raw)-set(DEFAULTS)-{'query','queries','city'}: raise ValueError('Неизвестные настройки')
    s=DEFAULTS|raw
    if 'queries' in raw:
        values=raw['queries']
        if not isinstance(values,list) or len(values)>20: raise ValueError('Некорректный queries')
        normalized=[]; keys=set()
        for value in values:
            if not isinstance(value,str) or not value.strip() or len(value)>120 or re.search(r'[\x00-\x1f\x7f]|://|www\.',value,re.I): raise ValueError('Некорректный queries')
            value=value.strip(); key=value.casefold()
            if key not in keys: normalized.append(value); keys.add(key)
        s['queries']=normalized
        if 'query' not in raw: s['query']=normalized[0] if normalized else ''
    elif 'query' not in raw:
        s['query']=''
    for k in ('query','city'):
        v=s.get(k)
        optional=k=='query' and not s.get('queries')
        if not isinstance(v,str) or (not v.strip() and not optional) or len(v)>120 or re.search(r'[\x00-\x1f\x7f]|://|www\.',v,re.I): raise ValueError('Некорректный '+k)
        s[k]=v.strip()
    if 'queries' in s: s['query']=s['queries'][0] if s['queries'] else ''
    elif not s['query']: s['queries']=[]
    for k,lo,hi in (('limit',1,10000),('reviews_min',0,10**9),('reviews_max',0,float('inf')),('budget_seconds',10,600),('discovery_passes',1,6)):
        if type(s[k]) is not int or not lo<=s[k]<=hi: raise ValueError('Некорректный '+k)
    for k in ('include_moscow_region','hide_networks','phone_required','telegram_required','whatsapp_required','email_required','until_target','finish_target','ranges_mode','rating_enabled','reviews_enabled','reviews_max_enabled','include_unrated','branches_enabled','site_enabled','smart_search'):
        if type(s[k]) is not bool: raise ValueError('Некорректный '+k)
    for k in ('rating_min','rating_max'):
        v=s[k]
        if type(v) not in (int,float) or not 0<=v<=5 or not math.isfinite(v): raise ValueError('Некорректный '+k)
    if s['rating_enabled'] and s['rating_min']>s['rating_max']: raise ValueError('rating_min не может превышать rating_max')
    if s['reviews_enabled'] and s['reviews_max_enabled'] and s['reviews_min']>s['reviews_max']: raise ValueError('reviews_min не может превышать reviews_max')
    if s['weak_match'] not in ('all','any'): raise ValueError('Некорректный weak_match')
    if type(s['branches_min']) is not int or not 1<=s['branches_min']<=10000: raise ValueError('Некорректный branches_min')
    if s['branches_max'] is not None and (type(s['branches_max']) is not int or not 1<=s['branches_max']<=10000): raise ValueError('Некорректный branches_max')
    if s['branches_enabled'] and s['branches_max'] is not None and s['branches_min']>s['branches_max']: raise ValueError('branches_min не может превышать branches_max')
    if s['hide_networks'] and (s['branches_enabled'] and s['branches_min']>1): raise ValueError('Конфликт: hide_networks несовместим с branches_min > 1')
    if s['site_mode'] not in ('any','with','without'): raise ValueError('Некорректный site_mode')
    if s['finish_target'] and not (s['ranges_mode'] and s['until_target']): raise ValueError('finish_target requires ranges_mode and until_target')
    if type(s['contact_filters_version']) is not int or s['contact_filters_version'] not in (0,1,2): raise ValueError('Некорректный contact_filters_version')
    for key in ('telegram_channel_required','vk_community_required','telegram_bot_required'):
        if type(s[key]) is not bool: raise ValueError('Некорректный '+key)
    if type(s['vk_required']) is not bool: raise ValueError('Некорректный vk_required')
    if s['message_match'] not in ('any','all'): raise ValueError('Некорректный message_match')
    return s

import time
import json
import hashlib
import socket
import subprocess
import ipaddress
from urllib.parse import urlparse, urljoin, quote
from html.parser import HTMLParser


class _ContactAnchors(HTMLParser):
    """Read actual anchors, not HTML-looking strings in comments/scripts."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors=[]; self.active=None; self.ignored=[]

    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','head','template'):
            self.ignored.append(tag)
        if self.ignored: return
        if tag=='a':
            self.active=[dict(attrs).get('href') or '',[]]

    def handle_data(self,data):
        if not self.ignored and self.active is not None:
            self.active[1].append(data)

    def handle_endtag(self,tag):
        if self.ignored:
            if tag==self.ignored[-1]: self.ignored.pop()
            return
        if tag=='a' and self.active is not None:
            self.anchors.append((self.active[0],' '.join(self.active[1])))
            self.active=None


def safe_link(value):
    if not isinstance(value,str) or len(value)>2048 or re.search(r'[\x00-\x20\x7f\\\\]',value): return None
    try:
        u=urlparse(value)
        if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.port not in (None,80,443): return None
        if u.hostname.casefold() in ('localhost','localhost.localdomain') or u.hostname.casefold().endswith(('.local','.localhost','.internal')): return None
        try:
            if not ipaddress.ip_address(u.hostname).is_global: return None
        except ValueError:
            # Reject alternative numeric IP syntaxes (curl/browser normalize them).
            if re.fullmatch(r'(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*',u.hostname,re.I): return None
            if '.' not in u.hostname or not re.fullmatch(r'[\w.-]+',u.hostname) or u.hostname.endswith('.'): return None
        return value
    except ValueError: return None

def social_link(value):
    """Encode literal spaces only in an observed WhatsApp ?text value."""
    if not isinstance(value,str): return None
    if ' ' not in value: return safe_link(value)
    if re.search(r'[\x00-\x1f\x7f\\\\]',value): return None
    try:
        u=urlparse(value)
        if u.scheme!='https' or u.hostname not in ('wa.me','api.whatsapp.com','whatsapp.com'): return None
        parts=u.query.split('&'); changed=False; encoded=[]
        for part in parts:
            key,sep,val=part.partition('=')
            if ' ' in part:
                if key!='text' or not sep: return None
                val=val.replace(' ','%20'); changed=True
            encoded.append(key+sep+val)
        if not changed: return None
        normalized=u._replace(query='&'.join(encoded)).geturl()
        return safe_link(normalized)
    except ValueError: return None


def public_doh_ips(host):
    """Bounded fallback for an OS resolver failure; never changes system DNS."""
    if not isinstance(host,str) or not safe_link('https://'+host+'/'):
        raise p.Unavailable('Некорректный публичный DNS хост')
    try:
        done=subprocess.run(['curl','--noproxy','*','--proto','=https','--fail','-sS',
            '--connect-timeout','2','--max-time','4','--max-filesize','65536',
            '--resolve','cloudflare-dns.com:443:1.1.1.1','-H','Accept: application/dns-json',
            'https://cloudflare-dns.com/dns-query?name='+quote(host,safe='')+'&type=A'],
            capture_output=True,timeout=5)
        if done.returncode or len(done.stdout)>65536:
            raise ValueError('DNS failed')
        data=json.loads(done.stdout)
        if data.get('Status')!=0:
            raise ValueError('DNS failure status')
        answers=[row['data'] for row in data.get('Answer',[]) if isinstance(row,dict) and row.get('type')==1]
        if not answers or any(not isinstance(ip,str) or not ipaddress.ip_address(ip).is_global for ip in answers):
            raise ValueError('Non-public DNS fallback')
        return sorted(set(answers))
    except (OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
        raise p.Unavailable('Резервное разрешение публичного DNS недоступно') from exc


def resolve_public(host,port):
    # A private OS answer remains rejected; only resolver failure gets fallback.
    import sys
    code='import socket,json,sys; print(json.dumps(sorted({a[4][0] for a in socket.getaddrinfo(sys.argv[1],int(sys.argv[2]),type=socket.SOCK_STREAM)})))'
    try:
        proc=subprocess.run([sys.executable,'-I','-c',code,host,str(port)],capture_output=True,timeout=5)
    except (OSError,subprocess.TimeoutExpired):
        return public_doh_ips(host)
    if proc.returncode:
        return public_doh_ips(host)
    try:
        ips=json.loads(proc.stdout)
        if not isinstance(ips,list) or not ips or any(not isinstance(ip,str) or not ipaddress.ip_address(ip).is_global for ip in ips):
            raise ValueError('private DNS')
        return ips
    except (ValueError,TypeError) as exc:
        raise p.Unavailable('Публичный DNS недоступен или адрес запрещён') from exc

from maps_pacing import MapsPacing
from contextlib import nullcontext
import threading

_MAPS_PACING=MapsPacing()

class SafeHTTP(p.PublicHTTP):
    """Bounded, pinned public requests; sequential reader and process Maps gate.

    Local post-response pause >=0.5s, increasing on repeated transport/5xx
    failures. Source blocks stop this process, never retried automatically.
    """
    def __init__(self,evidence_dir=None):
        super().__init__(evidence_dir=evidence_dir)
        self._request_lock=threading.Lock()

    def get(self,url):
        started=time.monotonic()
        if not self._request_lock.acquire(timeout=15):
            raise p.Unavailable('Лимит ожидания HTTP читателя')
        try:
            self.last_http_status=None
            client_redirects=0; client_host=None
            for redirect in range(5):
                if not safe_link(url): raise p.Unavailable('Небезопасный URL источника')
                maps=p.domain(url) in ('yandex.ru','yandex.com')
                if maps and urlparse(url).path.startswith('/maps/'):
                    from urllib.parse import parse_qsl,urlencode,urlunparse
                    u=urlparse(url)
                    query=[(k,v) for k,v in parse_qsl(u.query,keep_blank_values=True) if k!='lang']
                    url=urlunparse(u._replace(query=urlencode(query+[('lang','ru')])))
                guard=_MAPS_PACING.slot(started+15,p.Unavailable,p.Blocked) if maps else nullcontext()
                with guard:
                    destination,text=self._hop(url,started,maps)
                if not destination and not maps:
                    # Only an entire inline literal redirect shell is supported.
                    # Never evaluate JS or mine assignments inside application code.
                    shell=re.fullmatch(r'''\s*<script\b[^>]*>\s*(?:window\.)?location(?:\.href)?\s*=\s*(["'])([^"'\\]+)\1\s*;?\s*</script>\s*''',text,re.I)
                    if shell:
                        target=urljoin(url,shell[2]); old=urlparse(url); new=urlparse(target)
                        if (safe_link(target) and new.hostname==old.hostname
                            and (new.port or (443 if new.scheme=='https' else 80)) in (80,443)
                            and (new.scheme==old.scheme or (old.scheme=='http' and new.scheme=='https'))):
                            if client_redirects>=2:raise p.Unavailable('Лимит клиентских перенаправлений')
                            client_redirects+=1;client_host=old.hostname;destination=target
                if destination:
                    if client_host:
                        old=urlparse(url); new=urlparse(destination)
                        if (not safe_link(destination) or new.hostname!=client_host
                            or not (new.scheme==old.scheme or (old.scheme=='http' and new.scheme=='https'))):
                            raise p.Unavailable('Небезопасное клиентское перенаправление')
                    url=destination
                else: return text
            raise p.Unavailable('Слишком много перенаправлений')
        finally:
            self._request_lock.release()

    def _hop(self,url,started,maps):
        u=urlparse(url); port=u.port or (443 if u.scheme=='https' else 80)
        try: ips=resolve_public(u.hostname,port)
        except p.Unavailable:
            if maps: _MAPS_PACING.failure()
            raise
        if maps:
            before_request=getattr(_MAPS_PACING,'request_start',None)
            if before_request is not None:before_request(started+15,p.Unavailable,p.Blocked)
        remaining=15-(time.monotonic()-started)
        if remaining<=0: raise p.Unavailable('Лимит HTTP страницы')
        # Prefer public IPv4 when both families exist; retain pinned IPv6-only access.
        # An unreachable first AAAA must not make every saved card unavailable.
        ip=next((value for value in ips if ':' not in value),ips[0]); pin='['+ip+']' if ':' in ip else ip
        try:
            proc=subprocess.run(['curl','--noproxy','*','-sS','-i','--max-redirs','0','--proto','=http,https','--connect-timeout','5','--max-time',str(max(0.001,remaining)),'--max-filesize','8000000','--resolve',u.hostname+':'+str(port)+':'+pin,'-A','Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0 Safari/537.36',url],capture_output=True,timeout=remaining+1)
        except (OSError,subprocess.TimeoutExpired) as exc:
            if maps: _MAPS_PACING.failure()
            raise p.Unavailable('Ограниченный HTTP запрос не выполнен') from exc
        finally:
            if maps: self.last_maps=time.monotonic()
        raw=proc.stdout; head,sep,body=raw.partition(bytes([13,10,13,10]))
        match=re.match(rb'HTTP/\S+ (\d+)',head); status=int(match[1]) if match else 0
        self.last_http_status=status or None
        if self.evidence_dir:
            self.evidence_dir.mkdir(parents=True,exist_ok=True); key=hashlib.sha256(url.encode()).hexdigest()[:20]
            (self.evidence_dir/(key+'.html')).write_bytes(body)
            (self.evidence_dir/(key+'.json')).write_text(json.dumps(dict(url=url,checked_at=p.stamp(),http_status=status,curl_exit=proc.returncode,bytes=len(body)),ensure_ascii=False),encoding='utf-8')
        # A genuine block wins even if curl also reports a partial response.
        if status in (403,429):
            retry=re.search(rb'(?im)^retry-after:\s*(.+)',head)
            reason='Источник остановлен: HTTP '+str(status)
            if maps:
                _MAPS_PACING.block(reason,retry[1].decode('ascii','replace') if retry else None)
                raise p.Blocked(reason)
            # A business website is optional enrichment, not the Maps source.
            raise p.Unavailable('Сайт недоступен: HTTP '+str(status))
        if proc.returncode or status>=500:
            if maps:
                _MAPS_PACING.failure()
                retry=re.search(rb'(?im)^retry-after:\s*(.+)',head)
                if retry: _MAPS_PACING.defer(retry[1].decode('ascii','replace'))
            raise p.Unavailable('Ограниченный HTTP источник недоступен: '+str(status))
        if status in (301,302,303,307,308):
            loc=re.search(rb'(?im)^location:\s*(.+)',head)
            if not loc: raise p.Unavailable('Редирект без адреса')
            return urljoin(url,loc[1].decode('utf-8','replace').strip()),None
        if status!=200: raise p.Unavailable('Публичный HTTP статус '+str(status))
        text=body.decode('utf-8','replace')
        try: p.assert_page(text)
        except p.Blocked as exc:
            if maps: raise
            # Do not solve or retry a site's challenge; skip this document.
            raise p.Unavailable('Сайт недоступен: '+str(exc)) from exc
        if maps: _MAPS_PACING.success()
        return None,text

def parse_businesses(text,include_promoted=False,include_geography=False):
    """Decode real SSR businesses; promotion is metadata, not qualification.

    Modern strict-range and network searches may use promoted *business
    objects*, never advertising banners. Legacy point policy is unchanged.
    """
    promoted={}
    geography={}
    geography_objects=[] if include_promoted and include_geography else None
    if include_promoted:
        p.assert_page(text)
        businesses=[]
        ad_keys=('isAdvertisement','isAdvert','advertisement','isPromoted','isAd','advert')
        for d in p.objects(text):
            # Retain only geography-capable objects from this same decoding pass.
            # Do this before the business-type gate: geography historically used
            # all SSR objects, including alternate typed copies of a business.
            if geography_objects is not None and isinstance(d.get('fullAddress'),str) and isinstance(d.get('ratingData'),dict):
                geography_objects.append(d)
            if d.get('type') not in (None,'business'): continue
            if not isinstance(d.get('fullAddress'),str) or not isinstance(d.get('ratingData'),dict): continue
            oid=str(d.get('id') or d.get('businessId') or '')
            if not oid.isdigit(): continue
            promoted[oid]=any(bool(d.get(k)) for k in ad_keys)
            businesses.append({k:v for k,v in d.items() if k not in ad_keys})
        # Preserve the existing blocked/empty/unavailable semantics.
        rows=p.parse_businesses(json.dumps(businesses,ensure_ascii=False)) if businesses else p.parse_businesses(text)
    else:
        rows=p.parse_businesses(text)
    if include_geography:
        from smart_search import geography_by_identity
        geography=geography_by_identity(geography_objects if geography_objects is not None else p.objects(text))
    for row in rows:
        row.update(geography.get((row['id'],row['address']),{}))
        row['promoted']=promoted.get(row['id'],False)
        chain=row['chain']; cid=chain.get('id') if isinstance(chain,dict) else None
        if type(cid) not in (str,int) or not str(cid).strip(): row['chain']={}
    return rows

def advertised_site(row):
    """A social/messenger profile is not an advertised official website."""
    excluded=('yandex.ru','yastatic.net','2gis.ru','t.me','telegram.me','telegram.org','wa.me','whatsapp.com','vk.com','vk.ru','instagram.com','facebook.com','ok.ru','youtube.com','youtu.be','viber.com')
    for value in [row.get('site')]+list(row.get('urls',[])):
        link=value.get('url') if isinstance(value,dict) else value
        if not isinstance(link,str): continue
        host=p.domain(link)
        if urlparse(link).scheme in ('http','https') and host and not any(host==h or host.endswith('.'+h) for h in excluded): return link
    return None

def valid_public_channel(link,channel):
    """Validate published destinations, never infer accounts from phone numbers."""
    from urllib.parse import parse_qs
    if not social_link(link): return False
    u=urlparse(link); path=u.path.strip('/'); host=p.domain(link)
    if channel=='telegram':
        return host in ('t.me','telegram.me') and bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{3,31}',path)) and path.lower() not in ('share','proxy','socks','login','addstickers','addemoji','iv','joinchat')
    if channel=='whatsapp':
        if host=='wa.me': return bool(re.fullmatch(r'[1-9][0-9]{6,14}|message/[A-Za-z0-9_-]{6,}',path))
        if host in ('api.whatsapp.com','whatsapp.com') and path=='send':
            return bool(re.fullmatch(r'\+?[1-9][0-9]{6,14}',parse_qs(u.query).get('phone',[''])[0]))
        return False  # A channel/group invite is not a direct message destination.
    if channel=='vk':
        content=bool(re.fullmatch(r'(?:wall|video|videos|photo|photos|album|albums|audio|audios|clip|clips|topic|market|product|app)-?\d+(?:_\d+)*',path,re.I))
        return host in ('vk.com','vk.ru') and not content and bool(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{1,99}',path)) and path.lower() not in ('share.php','login','feed','away.php','im','join','video','wall','apps','settings')
    return False

class Reader:
    def __init__(self,fetch=None,sheets=None,clock=None,evidence_dir=None,local_known=None,*,prototype_workers=1,contact_workers=0,contact_fetch_factory=None):
        if type(contact_workers) is not int or contact_workers not in (0,1,2,4):raise ValueError('Invalid contact_workers')
        if contact_workers and fetch is not None and contact_fetch_factory is None:raise ValueError('Independent contact_fetch_factory required')
        self.contact_workers=contact_workers
        self.contact_fetch_factory=contact_fetch_factory or (lambda:SafeHTTP(evidence_dir=evidence_dir).get)
        if type(prototype_workers) is not int or prototype_workers not in (1,2,4):raise ValueError('prototype_workers must be 1, 2 or 4')
        self.prototype_workers=prototype_workers
        if prototype_workers>1 and fetch is None:
            raise ValueError('Prototype requires an explicit thread-safe bounded transport')
        transport=getattr(fetch,'__self__',None)
        if hasattr(transport,'workers') and transport.workers!=prototype_workers:
            raise ValueError('Prototype Reader and transport capacities must match')
        self.evidence_dir=Path(evidence_dir) if evidence_dir else None
        self.local_known=local_known or (lambda:set())
        self.fetch=fetch or SafeHTTP(evidence_dir=evidence_dir).get
        self.sheets=sheets or p.read_sheets
        self.clock=clock or time.monotonic
    def run(self,settings,emit,cancel,*,resume=None):
        s=validate_settings(settings); start=self.clock(); results=[]; limitations=[]; errors=[]
        modern=s['ranges_mode'] and s['until_target']
        explicit_contacts=(modern and s['contact_filters_version']>=1) or s['contact_filters_version']==2
        filtered_contacts=explicit_contacts and any(s[k] for k in ('phone_required','telegram_required','telegram_channel_required','telegram_bot_required','whatsapp_required','vk_required','vk_community_required','email_required'))
        finish=s['finish_target']
        preparation_start=None
        from search_checkpoint import validate_checkpoint,seal_checkpoint
        restored=validate_checkpoint(resume,s) if resume is not None else {}
        # Preserve only planner provenance, not any extra qualification state.
        context_state={k:copy.deepcopy(restored[k]) for k in ('fresh_context','warm_frontier') if k in restored}
        if restored and not finish: raise ValueError('Resume requires finish_target')
        results=copy.deepcopy(restored.get('acceptedresults',[]))
        from contact_pipeline import ContactPipeline
        pipeline=ContactPipeline(workers=self.contact_workers,fetch_factory=self.contact_fetch_factory,cancel=cancel,state=restored.get('contact_pipeline')) if self.contact_workers and finish and modern and filtered_contacts else None
        previous_elapsed=restored.get('progress',{}).get('elapsed_seconds',0)
        previous_collection=restored.get('progress',{}).get('collection_elapsed_seconds',previous_elapsed)
        previous_preparation=restored.get('progress',{}).get('preparation_elapsed_seconds',0)
        frontier=copy.deepcopy(restored.get('frontier',[])); frontier_initialized=restored.get('frontier_initialized',False)
        pendingcandidates=copy.deepcopy(restored.get('pendingcandidates',[])); active_candidate=None
        lookahead=copy.deepcopy(restored.get('page_lookahead',dict(urls=[],draining=False)))
        # Default: one synchronous coordinator. The explicit prototype may own
        # bounded I/O-only workers; all decoding/state/qualification stays here.
        # Slots count HTTP, or one cheap candidate.
        queue_state=copy.deepcopy(restored.get('cooperative_queue',dict(slots=0,picks=0)))
        producer_busy=False
        queue_capacity=128
        candidate_tail=copy.deepcopy(restored.get('candidate_tail',[]))
        if len(pendingcandidates)>queue_capacity:
            candidate_tail=pendingcandidates[queue_capacity:]+candidate_tail
            del pendingcandidates[queue_capacity:]
        def admit(rows=()):
            # Overflow is a committed response tail, not a second active queue.
            # Never request another source until this tail has been admitted.
            present={r['id'] for r in pendingcandidates+candidate_tail}
            candidate_tail.extend(r for r in rows if r['id'] not in present and 'org:'+r['id'] not in seen)
            room=queue_capacity-len(pendingcandidates)
            pendingcandidates.extend(candidate_tail[:room]);del candidate_tail[:room]

        queued_urls=set(restored.get('queuedURLs',[])); used_seeds={tuple(x) for x in restored.get('usedseeds',[])}
        fingerprints={(x[0],tuple(x[1])) for x in restored.get('fingerprints',[])}
        sourcecache=copy.deepcopy(restored.get('sourcecache',{}))
        seen=set(restored.get('seenorg',[])); chain_cache=copy.deepcopy(restored.get('chain_cache',{})); network_sources=copy.deepcopy(restored.get('network_sources',{}))
        accepted_chains=set(restored.get('acceptedchains',[])); observations=copy.deepcopy(restored.get('observations',{})); harvested=copy.deepcopy(restored.get('harvested',[]))
        query_categories={k:set(v) for k,v in restored.get('query_categories',{}).items()}
        enriched=set(restored.get('enriched',[])); metrics_cache=copy.deepcopy(restored.get('metricscache',{}))
        contact_documents=copy.deepcopy(restored.get('contact_documents',{}))
        social_preview_cache={}
        collecting=modern
        collection_active=False
        collection_reason=None
        class CollectionBudget(Exception): pass
        def collection_summary():
            # Completed bounded attempts include unavailable pages; ready is
            # successful coverage, not how many companies were processed.
            prepared=sum(c.get('preparation_status')=='ready' for c in results)
            partial=sum(c.get('preparation_status')=='partial' for c in results)
            from contact_preparation import preparation_remaining
            pending=sum(preparation_remaining(c)>0 for c in results)
            limited=sum(bool(c.get('contact_preparation',{}).get('limited_count')) for c in results)
            return dict(enabled=True,shortlisted=len(results),prepared=prepared+partial,ready=prepared,partial=partial,pending=pending,limited=limited,reason=collection_reason)
        def preparation_summary():
            counts=collection_summary()
            retryable=counts['pending']>0 or bool(pipeline and len(results)<s['limit'] and pipeline.pending())
            return dict(collection=counts,preparation_pending=counts['pending'],preparation_resumable=bool(finish and retryable))
        progress=dict(stage='initializing',fetched=0,candidates=0,accepted=0,rejected=0,elapsed_seconds=0,target=s['limit'],frontier_size=0,pass_index=0,new_candidates=0,last_url=None)
        progress.update(restored.get('progress',{}))
        rejection_counts=copy.deepcopy(restored.get('rejection_counts',{})); rejected_samples=copy.deepcopy(restored.get('rejected_samples',[])); reviewed_ids=set(restored.get('reviewed_ids',[]))
        def checkpoint():
            safe_seen=seen.copy()
            if active_candidate is not None and not any(c['key']=='org:'+active_candidate['id'] for c in results):safe_seen.discard('org:'+active_candidate['id'])
            return seal_checkpoint(s,dict(**context_state,**({'contact_pipeline':pipeline.snapshot()} if pipeline else {}),contact_documents=contact_documents,candidate_tail=candidate_tail,cooperative_queue=queue_state,page_lookahead=lookahead,phase='collecting' if preparation_start is None else 'preparing',frontier=frontier,frontier_initialized=frontier_initialized,pendingcandidates=[r for r in pendingcandidates if 'org:'+r['id'] not in safe_seen],queuedURLs=sorted(queued_urls),usedseeds=[list(x) for x in used_seeds],fingerprints=[[x[0],list(x[1])] for x in fingerprints],seenorg=sorted(safe_seen),acceptedchains=sorted(accepted_chains),observations=observations,harvested=harvested,metricscache=metrics_cache,sourcecache=sourcecache,acceptedresults=results,discovery=discovery,progress=progress,rejection_counts=rejection_counts,rejected_samples=rejected_samples,reviewed_ids=sorted(reviewed_ids),enriched=sorted(c['key'] for c in results if c.get('preparation_status') in ('ready','partial')),public_queries=sorted(public_queries),network_sources=network_sources,chain_cache=chain_cache,query_categories={k:sorted(v) for k,v in query_categories.items()}))
        def reviewed(row):
            reviewed_ids.add(row['id'])
            progress['reviewed']=len(reviewed_ids)
        blocked_pending=False
        def reject(reason,record):
            progress['rejected']+=1
            rejection_counts[reason]=rejection_counts.get(reason,0)+1
            if len(rejected_samples)<50:
                rejected_samples.append(dict(key=record['key'],name=record['name'][:300],rating=record['rating'],address=record['address'][:500],maps_url=record['maps_url'],source_url=record['evidence'][0]['url'],reason=reason))
        def publish(checkpoint_dirty=False):
            progress['elapsed_seconds']=round(previous_elapsed+max(0,self.clock()-start),3)
            progress['collection_elapsed_seconds']=round(previous_collection+max(0,(preparation_start if preparation_start is not None else self.clock())-start),3)
            progress['preparation_elapsed_seconds']=round(previous_preparation+max(0,self.clock()-preparation_start),3) if preparation_start is not None else previous_preparation
            progress['reviewed']=len(reviewed_ids)
            progress['candidates_per_second']=round(len(reviewed_ids)/progress['elapsed_seconds'],4) if progress['elapsed_seconds']>0 else 0
            if modern:
                counts=collection_summary()
                progress.update(shortlisted=counts['shortlisted'],prepared=counts['prepared'])
                if collecting: progress['stage']='collecting'
                elif progress['stage']!='finished': progress['stage']='preparing'
            if pipeline:
                progress.update(pipeline.metrics())
                progress.update(candidates_seen=progress['candidates'],contacts_checking=progress['contact_checking'],qualified=len(results),preparation_complete=sum(c.get('contact_preparation',{}).get('complete') is True for c in results))
            change=copy.deepcopy(dict(progress=progress,results=results,summary=dict(discovery=discovery,rejection_counts=rejection_counts,**(preparation_summary() if modern else {}))))
            # seal_checkpoint already detaches every private cache. Copy only
            # the small public update, not the complete sealed snapshot again.
            if finish and checkpoint_dirty:change['checkpoint']=checkpoint()
            emit(change)
        def check():
            if cancel.is_set(): raise p.Stopped('cancelled')
            # Finish-target preparation drains finite company queues with fresh
            # slice budgets; a shared search deadline must not starve later rows.
            if not finish and self.clock()-start>=s['budget_seconds']: raise p.BudgetExpired('deadline')
            if blocked_pending: raise p.Blocked('Публичная страница заблокирована; альтернативы остановлены')
            # Reserve the final quarter of the SAME job deadline for preparation.
            if collection_active and not finish and self.clock()-start>=s['budget_seconds']*0.75:
                raise CollectionBudget()
        def operation(fn):
            nonlocal blocked_pending
            check()
            try: return fn()
            except p.Blocked:
                # A real block must never be masked by the collection reserve.
                blocked_pending=True
                raise
            finally: check()
        class SearchCap(p.Stopped): pass
        page_cache={}; public_queries=set(restored.get('public_queries',[]))
        def parallel_page(url,commit):
            """Opt-in bounded I/O window; coordinator owns every decode/write.

            One needed request plus up to workers-1 existing frontier URLs. No
            background work survives this call, including error/cancel exits.
            """
            nonlocal producer_busy,blocked_pending
            extras=[];reserved={url}
            if self.prototype_workers>1:
                for item in frontier:
                    target=item[0]
                    if target not in reserved and target not in sourcecache and target not in page_cache:
                        extras.append(target);reserved.add(target)
                    if len(extras)>=self.prototype_workers-1:break
            if (self.prototype_workers==1 or not finish or not collection_active
                or producer_busy or candidate_tail or len(pendingcandidates)>=queue_capacity
                or len(results)>=s['limit'] or not extras):
                text=self.fetch(url);page_cache[url]=text
                if p.domain(url)=='yandex.ru' and '/search/' in urlparse(url).path:
                    from discovery_links import observed_pagination
                    sourcecache[url]=dict(rows=parse_businesses(text,include_promoted=True,include_geography=s['smart_search']),pagination=observed_pagination(text,url),checked_at=p.stamp())
                if commit is not None:commit(text)
                return text
            from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
            # Snapshot unique reservations before dispatch. No replenishment:
            # newly discovered URLs cannot expand this bounded window.
            check()
            progress['fetched']+=len(extras);public_queries.update(extras);publish()
            check()
            failures=[];window_blocked=threading.Event()
            def fetch_owned(target):
                # Workers only read cancellation and own this thread-safe latch;
                # no Reader mutable state, parsing or qualification runs here.
                if window_blocked.is_set():raise p.Blocked('Prototype source block latch')
                if cancel.is_set():raise p.Stopped('cancelled before prototype dispatch')
                try:return self.fetch(target)
                except p.Blocked:
                    window_blocked.set();raise
            with ThreadPoolExecutor(max_workers=self.prototype_workers,thread_name_prefix='maps-prefetch') as pool:
                owned={pool.submit(fetch_owned,target):target for target in [url]+extras}
                while owned:
                    done,_=wait(owned,return_when=FIRST_COMPLETED)
                    for future in done:
                        target=owned.pop(future)
                        try:
                            text=future.result();page_cache[target]=text
                            if p.domain(target)=='yandex.ru' and '/search/' in urlparse(target).path:
                                from discovery_links import observed_pagination
                                sourcecache[target]=dict(rows=parse_businesses(text,include_promoted=True,include_geography=s['smart_search']),pagination=observed_pagination(text,target),checked_at=p.stamp())
                            if target==url and commit is not None:commit(text)
                            if target in extras and not cancel.is_set() and not blocked_pending:
                                # Re-enter only the producer, from this coordinator;
                                # its page is already decoded, so no nested I/O.
                                producer_busy=True
                                try:next(discoveries(only_url=target),None)
                                finally:producer_busy=False
                            publish(True)
                        except BaseException as exc:
                            if isinstance(exc,p.Blocked):blocked_pending=True
                            failures.append((target,exc))
            # All admitted outcomes are committed before surfacing failure.
            for target,exc in failures:
                errors.append(dict(error=str(exc)[:400],url=target,phase='prototype_prefetch'))
                if target in extras and isinstance(exc,p.Unavailable) and not isinstance(exc,p.Blocked):
                    item=next((item for item in frontier if item[0]==target),None)
                    if item is not None:
                        frontier.remove(item)
                        discovery.append(dict(url=target,query_niche=item[2],seed=item[1],checked_at=p.stamp(),new_candidates=0,new=0,observed=0,status='unavailable',error=type(exc).__name__))
            fatal=next((exc for _,exc in failures if isinstance(exc,p.Blocked)),None)
            if fatal is not None:raise fatal
            primary=next((exc for target,exc in failures if target==url),None)
            if primary is not None:raise primary
            for target,exc in failures:
                if not isinstance(exc,p.Unavailable):raise exc
                limitations.append('Prototype frontier fetch unavailable: '+str(exc)[:200])
                # Cache the failure for this run; do not retry the same URL.
                page_cache[target]=exc
            return page_cache[url]
        def page(url,commit=None):
            nonlocal blocked_pending
            check()
            if finish and url not in page_cache and self.evidence_dir:
                key=hashlib.sha256(url.encode()).hexdigest()[:20]
                try:
                    metadata=json.loads((self.evidence_dir/(key+'.json')).read_text(encoding='utf-8'))
                    if metadata.get('url')==url and metadata.get('http_status')==200 and metadata.get('curl_exit')==0:
                        text=(self.evidence_dir/(key+'.html')).read_text(encoding='utf-8',errors='replace'); p.assert_page(text);page_cache[url]=text
                except (OSError,ValueError):pass
            if url not in page_cache:
                if finish and collection_active and not producer_busy:
                    producer_slot()
                    check()
                    queue_state['slots']+=1
                if s['until_target'] and p.domain(url)=='yandex.ru' and '/search/' in urlparse(url).path:
                    if not finish and len(public_queries)>=(1200 if modern else 60): raise SearchCap('discovery_cap')
                    public_queries.add(url)
                progress['last_url']=url.split('?',1)[0].split('#',1)[0]
                progress.pop('last_http_status',None)
                progress['fetched']+=1; publish()
                try:
                    if finish:
                        # Commit the returned page's observational data before a
                        # cancellation boundary; never lose a fetched batch.
                        text=parallel_page(url,commit)
                        # Keep the demanded response until page() returns even
                        # when it finished before all speculative responses.
                        while len(page_cache)>max(2,self.prototype_workers):
                            oldest=next(key for key in page_cache if key!=url)
                            page_cache.pop(oldest)
                        publish(True)
                        check()
                    else:page_cache[url]=operation(lambda:self.fetch(url))
                except p.Blocked:
                    blocked_pending=True
                    raise
                except p.Unavailable as exc: page_cache[url]=exc
                finally:
                    transport=getattr(self.fetch,'__self__',None)
                    http_status=getattr(transport,'last_http_status',None)
                    if type(http_status) is int: progress['last_http_status']=http_status
            value=page_cache[url]
            if isinstance(value,p.Unavailable): raise value
            if commit is not None:commit(value)
            return value
        discovery=copy.deepcopy(restored.get('discovery',[]))
        status='partial'; reason='source_exhausted'
        try:
            check(); progress['stage']='sheets_dedup'; publish()
            known=operation(self.sheets)
            if not isinstance(known,set): raise p.Unavailable('Sheets дедуп не подтвержден')
            local=operation(self.local_known)
            if not isinstance(local,set): raise p.Unavailable('Локальный дедуп не подтвержден')
            # Keep explicit owner exclusions separate from historical names:
            # an ordinary shared name is not proof of company identity.
            excluded_names={p.norm(name) for name in ('Cofix','Кофикс','Слепая Курица')}
            known=known|local
            def already_known(record):
                chain=record.get('chain_id')
                strong_keys={key for key in p.identity(record) if not key.startswith('name:')}
                return (bool(strong_keys&known)
                        or bool(chain and 'chain:'+str(chain) in known)
                        or p.norm(record.get('name','')) in excluded_names)
            progress['stage']='geography'; publish()
            roots={'Москва':'https://yandex.ru/maps/213/moscow/','Санкт-Петербург':'https://yandex.ru/maps/2/saint-petersburg/'}
            root=roots.get(s['city'])
            if not root:
                text=page('https://yandex.ru/maps/?text='+quote('город '+s['city']+', Россия'))
                geo_objects=list(p.objects(text))
                localities=[d for d in geo_objects if d.get('kind')=='locality' and p.norm(d.get('title') or d.get('name',''))==p.norm(s['city']) and str(d.get('geoId',d.get('geoid'))).isdigit()]
                ids={str(d.get('geoId',d.get('geoid'))) for d in localities}
                if len(ids)!=1: raise p.Unavailable('Город не подтвержден однозначно')
                city_id=ids.pop()
                # Numeric-only roots put "search" in the city-slug slot (404).
                # Prefer an exact, source-provided region URL for this city/id.
                roots_from_source={d['url'] for d in geo_objects if d.get('type')=='region' and p.norm(d.get('name',''))==p.norm(s['city']) and isinstance(d.get('url'),str) and re.fullmatch(r'https://yandex\.ru/maps/'+re.escape(city_id)+r'/[a-z0-9_-]+/',d['url'])}
                slugs={d['seoname'] for d in localities if isinstance(d.get('seoname'),str) and re.fullmatch(r'[a-z0-9_-]+',d['seoname'])}
                if len(roots_from_source)==1: root=roots_from_source.pop()
                elif len(slugs)==1: root='https://yandex.ru/maps/'+city_id+'/'+slugs.pop()+'/'
                else: root='https://yandex.ru/maps/'+city_id+'/'
            progress['stage']='discovery'; publish()
            niches=effective_queries(s)
            sources=discovery_sources(root,niches,s['city'],s['include_moscow_region'])
            limitations.append('Ограниченные публичные SSR поиски; не полная выдача города и не скрытая пагинация. Дополнительные запросы уточняют исходную нишу адресами из источника')
            for niche in niches:query_categories.setdefault(niche,set())
            def categories(row):
                return {p.norm(v.get('name','') if isinstance(v,dict) else v) for v in row.get('categories',[]) if v}
            def harvest(rows,url,checked_at,niche):
                if not s['until_target']: return
                for row in rows:
                    if row['id'] in observations or row['status'] not in ('open','operating') or not is_in_scope(row['address'],s['city'],s['include_moscow_region']): continue
                    if niche and not categories(row)&query_categories[niche]: continue
                    observed=row|dict(source_url=url,checked_at=checked_at,query_niche=niche)
                    observations[row['id']]=observed; harvested.append(observed)
                progress['candidates']=len(observations)
            def discoveries(only_url=None):
                nonlocal reason
                nonlocal frontier_initialized
                pending=frontier
                if not frontier_initialized:
                    pending.extend(sources); queued_urls.update(item[0] for item in sources); frontier_initialized=True
                max_passes=float('inf') if finish else ((1200 if modern else 60) if s['until_target'] else max(len(sources),s['discovery_passes']))
                attempted=0
                while pending and len(discovery)<max_passes:
                    if only_url is not None:
                        if attempted: return
                        index=next((i for i,item in enumerate(pending) if item[0]==only_url),None)
                        if index is None: return
                        pending.insert(0,pending.pop(index))
                    if only_url is None and s['ranges_mode'] and s['until_target']:
                        if finish:
                            from adaptive_discovery import prioritize_frontier
                            prioritize_frontier(pending,discovery,results)
                        else:
                            # Preserve legacy breadth-first ordering.
                            pending.sort(key=lambda item: (0,0) if item[1] is None else ((1,item[1].get('depth',1)) if item[1].get('strategy')=='observed_pagination' else (2,0)))
                    # Reserve most of the original budget for qualification.
                    if len(discovery)>=len(sources) and not s['until_target'] and s['smart_search'] and observations and (self.clock()-start>=s['budget_seconds']*0.35 or enough_points()): break
                    check(); url,seed,niche=pending[0]; attempted+=1
                    progress.update(frontier_size=len(pending),pass_index=len(discovery)+1,new_candidates=0)
                    progress['stage']='discovery'; publish()
                    report=dict(url=url,query_niche=niche,seed=seed,checked_at=None,new_candidates=0,new=0,observed=0,status='requesting')
                    discovery.append(report)
                    try:
                        if url in sourcecache:
                            rows=copy.deepcopy(sourcecache[url]['rows']); pagination=sourcecache[url]['pagination']
                        else:
                            search_text=page(url)
                            if finish and url in sourcecache:
                                # page() committed this exact successful response before
                                # its cancellation boundary. Do not decode the SSR twice.
                                rows=copy.deepcopy(sourcecache[url]['rows']); pagination=sourcecache[url]['pagination']
                            else:
                                rows=parse_businesses(search_text,include_promoted=(s['ranges_mode'] or (s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None))),include_geography=s['smart_search'])
                                from discovery_links import observed_pagination
                                pagination=observed_pagination(search_text,url)
                                sourcecache[url]=dict(rows=copy.deepcopy(rows),pagination=pagination)
                        pending.pop(0)
                    except p.Unavailable as exc:
                        if not isinstance(exc,p.Blocked): pending.pop(0)
                        report['status']='blocked' if isinstance(exc,p.Blocked) else 'unavailable'; report['error']=type(exc).__name__; report['checked_at']=p.stamp()
                        publish()
                        if isinstance(exc,p.Blocked) or (len(sources)==1 and not observations): raise
                        limitations.append('Дополнительный публичный поиск недоступен (сохранены прежние результаты): '+str(exc)[:200])
                        if s['until_target'] or len(sources)>1:
                            if s['ranges_mode'] and s['until_target']: yield []
                            continue
                        return
                    checked_at=p.stamp()
                    report.update(checked_at=checked_at,status='parsed',observed=len(rows))
                    if s['until_target']:
                        from discovery_links import observed_pagination
                        for next_url in pagination:
                            if next_url in queued_urls: continue
                            queued_urls.add(next_url)
                            pending.append((next_url,dict(strategy='observed_pagination',source_url=url,checked_at=checked_at,depth=(seed or {}).get('depth',0)+1),niche))
                    fingerprint=(niche,tuple(sorted(r['id'] for r in rows)))
                    if fingerprint in fingerprints:
                        report.update(status='repeated_page',new_candidates=0); publish()
                        if finish: yield []
                        continue
                    fingerprints.add(fingerprint)
                    fresh=[]
                    for r in rows:
                        query_categories[niche].update(categories(r))
                        if r['id'] not in observations:
                            observed=r|dict(source_url=url,checked_at=checked_at,query_niche=niche)
                            observations[r['id']]=observed; fresh.append(observed)
                    fallback=[]
                    for r in rows:
                        address=r['address']
                        if not isinstance(address,str) or not is_in_scope(address,s['city'],s['include_moscow_region']): continue
                        if s['smart_search'] and r['status'] not in ('open','operating'): continue
                        parts=[part.strip() for part in address.split(',')]
                        city_index=next((i for i,part in enumerate(parts) if is_in_scope(part,s['city'],s['include_moscow_region'])),0)
                        # Use an observed street/locality component, not invented districts or niches.
                        tail=parts[city_index+1:]
                        if len(tail)<2: continue
                        refinement=tail[0]
                        if not 3<=len(refinement)<=100 or not re.fullmatch(r"[\w .()№’'\-]+",refinement) or not any(ch.isalpha() for ch in refinement): continue
                        fallback.append(dict(org_id=r['id'],address=address,refinement=refinement,source_url=url,checked_at=checked_at))
                    seeds=fallback
                    if s['smart_search']:
                        from smart_search import spread_refinements
                        eligible=[r|dict(source_url=url,checked_at=checked_at) for r in rows if is_in_scope(r['address'],s['city'],s['include_moscow_region']) and r['status'] in ('open','operating')]
                        seeds=spread_refinements(eligible,5 if s['until_target'] else s['discovery_passes']-1)+fallback
                    for seed in seeds:
                        refinement=seed['refinement']
                        seed_key=(niche,p.norm(refinement))
                        if seed_key in used_seeds or len(used_seeds)>=max_passes-1: continue
                        used_seeds.add(seed_key)
                        target=root+'search/'+quote((niche or 'организации')+' '+s['city']+' '+refinement,safe='')+'/'
                        if target in queued_urls: continue
                        queued_urls.add(target)
                        pending.append((target,seed,niche))
                    report['new_candidates']=len(fresh)
                    report['new']=len(fresh)
                    progress.update(frontier_size=len(pending),new_candidates=len(fresh))
                    if finish:admit(fresh)
                    progress['candidates']=len(observations); publish(True)
                    yield fresh
                if s['until_target'] and len(discovery)>=max_passes: reason='discovery_cap'
            def candidate(r):
                source=r['source_url']; discovery_checked_at=r['checked_at']
                advertised=advertised_site(r) if explicit_contacts else p.official_site(r)
                if s['contact_filters_version']==2 and advertised and p.domain(advertised)=='vk.me': advertised=None
                site=safe_link(advertised); chain=str(r['chain'].get('id') or '') or None
                record=dict(key='org:'+r['id'],name=r['name'],city=s['city'],category=', '.join(x.get('name','') if isinstance(x,dict) else str(x) for x in r['categories']),address=r['address'],phones=sorted({v for d in r['phones'] if isinstance(d,dict) for v in [p.phone(d.get('number',''))] if v}),emails=[],telegram=[],whatsapp=[],vk=[],site=site,site_present=bool(p.official_site(r)),maps_url=p.maps_url(r),rating=r['rating'],reviews=r['reviews'],chain_id=chain,promoted=r.get('promoted',False),evidence=[dict(url=source,kind='public_maps_ssr',checked_at=discovery_checked_at),dict(url=p.maps_url(r),kind='org_identity_from_ssr',checked_at=discovery_checked_at)],notes=[])
                from contact_preparation import official_site_candidates
                record['site_candidates']=official_site_candidates(r,source)
                if explicit_contacts: record['site_present']=bool(advertised)
                if (s['ranges_mode'] and s['until_target']) or s['contact_filters_version']==2:
                    # Only explicit SSR URLs are evidence, never inferred numbers.
                    for value in r.get('urls',[]):
                        link=value.get('url') if isinstance(value,dict) else value
                        if isinstance(link,str):
                            from html import escape
                            merge_social(record,'<a href="'+escape(link,quote=True)+'">SSR</a>')
                            if explicit_contacts and link.lower().startswith('mailto:'):
                                email=link[7:].split('?',1)[0]
                                if re.fullmatch(r'[\w.+-]+@[\w.-]+\.[a-zA-Zа-яА-Я]{2,}',email):record['emails'].append(email.casefold())
                return record
            def point_reason(r,c):
                if s['ranges_mode'] and needs_verification(r) and (s['rating_enabled'] or s['reviews_enabled'] or s['reviews_max_enabled']):
                    return 'rating_unverified'
                if s['ranges_mode']:
                    if s['rating_enabled']:
                        if r['rating'] is None:
                            if not s['include_unrated']: return 'rating_below_min'
                        elif r['rating']<s['rating_min']: return 'rating_below_min'
                        elif r['rating']>s['rating_max']: return 'rating_above_max'
                    if s['reviews_enabled']:
                        if r['reviews'] is None or r['reviews']<s['reviews_min']: return 'reviews_below_min'
                        if s['reviews_max_enabled'] and r['reviews']>s['reviews_max']: return 'reviews_above_max'
                    if s['site_enabled']:
                        if s['site_mode']=='with' and not c['site']: return 'site_required'
                        if s['site_mode']=='without' and c['site_present']: return 'site_excluded'
                    return None
                # Preserve legacy unconstrained defaults, but a new weak filter
                # treats an explicitly enabled ceiling of five as a criterion.
                rating_upper=s['rating_enabled'] and (s['rating_max']<5 or s['reviews_max_enabled'])
                allow_unrated=s['include_unrated'] and r['rating'] is None
                rating_failed=rating_upper and not allow_unrated and (r['rating'] is None or r['rating']>s['rating_max'])
                reviews_failed=s['reviews_max_enabled'] and not allow_unrated and (r['reviews'] is None or r['reviews']>s['reviews_max'])
                weak_reason=None
                if rating_failed and r['rating'] is None: weak_reason='rating_above_max'
                elif rating_upper and s['reviews_max_enabled'] and s['weak_match']=='any':
                    if rating_failed and reviews_failed: weak_reason='weak_criteria'
                elif rating_failed: weak_reason='rating_above_max'
                elif reviews_failed: weak_reason='reviews_above_max'
                checks=[('rating_below_min',s['rating_enabled'] and s['rating_min']>0 and not allow_unrated and (r['rating'] is None or r['rating']<s['rating_min'])),(weak_reason,bool(weak_reason)),('reviews_below_min',s['reviews_enabled'] and s['reviews_min']>0 and (r['reviews'] is None or r['reviews']<s['reviews_min'])),('site_required',s['site_enabled'] and s['site_mode']=='with' and not c['site']),('site_excluded',s['site_enabled'] and s['site_mode']=='without' and bool(p.official_site(r)))]
                return next((code for code,failed in checks if failed),None)
            # Restored enrichment and metric caches remain authoritative.
            def verify_metrics(r,c):
                # Only the modern strict-ranges contract changes; old API jobs
                # retain their documented missing-rating behavior.
                if not s['ranges_mode']: return None
                oid=r['id']; url=c['maps_url']
                if oid not in metrics_cache and not needs_verification(r): return None
                if oid not in metrics_cache:
                    progress['stage']='rating_verification'
                    try:
                        def commit_metrics(text):
                            if oid in metrics_cache:return
                            p.assert_page(text)
                            metrics_cache[oid]=detail_metrics(p.objects(text),oid)|dict(url=url,checked_at=p.stamp())
                        page(url,commit=commit_metrics)
                    except p.Blocked:
                        raise
                    except p.Unavailable:
                        metrics_cache[oid]=dict(rating=None,reviews=None,status='unavailable',ratingData=None,url=url,checked_at=p.stamp())
                metrics=metrics_cache[oid]
                r.update(rating=metrics['rating'],reviews=metrics['reviews'])
                c.update(rating=metrics['rating'],reviews=metrics['reviews'],rating_verification=metrics['status'])
                c['evidence'].append(dict(url=metrics['url'],kind='public_maps_detail_metrics',org_id=oid,checked_at=metrics['checked_at'],status=metrics['status'],ratingData=copy.deepcopy(metrics['ratingData'])))
                if metrics['status']!='verified':
                    c['notes'].append('Рейтинг и отзывы не подтверждены; нулевые значения источника не означают отсутствие оценок')
                    if s['rating_enabled'] or s['reviews_enabled'] or s['reviews_max_enabled']: return 'rating_unverified'
                return None
            def contact_reason(c):
                if s['contact_filters_version']<2 and (s['telegram_channel_required'] or s['vk_community_required'] or s['telegram_bot_required']): return 'message_required'
                if s['contact_filters_version']==2:
                    return message_contact_failure(c,s)
                if explicit_contacts:
                    if s['phone_required'] and not c['phones']: return 'phone_required'
                    chosen=[bool(c[field]) for flag,field in (('telegram_required','telegram'),('whatsapp_required','whatsapp'),('vk_required','vk'),('email_required','emails')) if s[flag]]
                    if chosen and not (all(chosen) if s['message_match']=='all' else any(chosen)): return 'message_required'
                    return None
                if modern: return None
                return next((flag for flag,field in (('phone_required','phones'),('telegram_required','telegram'),('whatsapp_required','whatsapp'),('email_required','emails')) if s[flag] and not c[field]),None)
            def merge_social(c,text):
                anchors=_ContactAnchors(); anchors.feed(text); anchors.close()
                for href,_ in anchors.anchors:
                    link=social_link(href)
                    if not link: continue
                    if link!=href:
                        c['evidence'].append(dict(kind='public_social_anchor_normalized',original_url=href,url=link,checked_at=p.stamp()))
                    host=p.domain(link)
                    for key,hosts in (('telegram',('t.me','telegram.me')),('whatsapp',('wa.me','api.whatsapp.com','whatsapp.com')),('vk',('vk.com','vk.ru','vk.me') if s['contact_filters_version']==2 else ('vk.com','vk.ru'))):
                        allowed=bool(canonical_url(link)) if s['contact_filters_version']==2 and key in ('telegram','vk') else (not explicit_contacts or valid_public_channel(link,key))
                        if host in hosts and allowed: c[key].append(link)
                for key in ('telegram','whatsapp','vk'): c[key]=sorted(set(c[key]))[:20]
            def enrich(c):
                nonlocal blocked_pending
                if finish and not collection_active:
                    from contact_preparation import drain_contacts
                    drain_contacts(c,fetch=self.fetch,check=check,clock=self.clock,persist=lambda:publish(True))
                    return
                if c['key'] in enriched: return
                enriched.add(c['key'])
                site=c['site']
                modern_contacts=(s['ranges_mode'] and s['until_target']) or s['contact_filters_version']==2
                def public_contacts(text,url):
                    if explicit_contacts:
                        p.assert_page(text)
                        text=re.sub(r'<!--.*?-->|<(script|style|head|template)\b[^>]*>.*?</\1\s*>',' ',text,flags=re.I|re.S)
                    found=p.contacts(text,url)
                    if explicit_contacts:
                        found['telegram']=[link for link in found['telegram'] if (canonical_url(link) if s['contact_filters_version']==2 else valid_public_channel(link,'telegram'))]
                    return found
                def document(url):
                    # Durable decoded step results, not HTML. A cancelled home
                    # or contact response resumes without repeating its HTTP.
                    if finish and url in contact_documents:return contact_documents[url]
                    data=None
                    def commit(text):
                        nonlocal data
                        if data is not None:return
                        found=public_contacts(text,url)
                        social=dict(telegram=[],whatsapp=[],vk=[],evidence=[])
                        merge_social(social,text)
                        anchors=_ContactAnchors();anchors.feed(text);anchors.close()
                        data=dict(found=found,social=social,anchors=anchors.anchors)
                        if finish:contact_documents[url]=data
                    page(url,commit=commit)
                    return data
                def merge_document(data):
                    for k in ('telegram','whatsapp','vk'):
                        c[k]=sorted(set(c[k]+data['social'][k]))[:20]
                    c['evidence']+=data['social']['evidence']
                # Explicit required contacts qualify during collection; optional
                # modern jobs keep their fast two-phase enrichment afterwards.
                if site:
                    progress['stage']='public_contacts'
                    try:
                        data=document(site); found=data['found']
                        for k in ('phones','emails','telegram'): c[k]=sorted(set(c[k]+found[k]))
                        c['notes']+=found['notes']; c['evidence'].append(dict(url=site,kind='public_contacts',checked_at=p.stamp()))
                        if not modern_contacts: c['telegram']=[]
                        merge_document(data)
                        if finish or ((not c['emails'] or not c['telegram'] or not c['whatsapp'] or not c['vk']) if modern_contacts else not c['emails']):
                            visited_contacts={site.split('#',1)[0]}
                            contact_limit=3 if finish else 1
                            for href,label in data['anchors']:
                                if len(visited_contacts)-1>=contact_limit: break
                                if not re.search(r'контакт|contacts?|contact\s+us|связаться|реквизит',href+' '+label,re.I): continue
                                if not href or href.startswith('#') or re.search(r'[\x00-\x20\x7f\\\\]',href): continue
                                try:
                                    contact_url=urljoin(site,href).split('#',1)[0]
                                    target=urlparse(contact_url); home=urlparse(site)
                                    if not safe_link(contact_url) or target.username is not None or target.password is not None: continue
                                    if p.domain(contact_url)!=p.domain(site): continue
                                    if (target.path or '/',target.query)==(home.path or '/',home.query): continue
                                except ValueError: continue
                                if contact_url in visited_contacts: continue
                                visited_contacts.add(contact_url)
                                try:
                                    contact_data=document(contact_url); contact_found=contact_data['found']
                                except p.Blocked:
                                    if s['until_target']: raise
                                    blocked_pending=True
                                    c['notes'].append('Страница контактов заблокирована; альтернатив нет')
                                    break
                                except p.Unavailable:
                                    c['notes'].append('Страница контактов недоступна; контакты главной сохранены, повторов нет')
                                    c['evidence'].append(dict(url=contact_url,kind='public_contacts_unavailable',checked_at=p.stamp()))
                                    continue
                                for k in ('phones','emails'): c[k]=sorted(set(c[k]+contact_found[k]))
                                merge_document(contact_data)
                                c['notes']+=contact_found['notes']
                                c['evidence'].append(dict(url=contact_url,kind='public_contacts',checked_at=p.stamp()))
                                if not finish: break
                    except p.Blocked:
                        if s['until_target']: raise
                        blocked_pending=True
                        c['notes'].append('Публичный сайт заблокирован; альтернатив нет')
                    except p.Unavailable:
                        c['notes'].append('Публичный сайт недоступен; контакты не дополнены, повторов нет')
                        limitations.append('Некоторые публичные сайты недоступны; см. заметки карточек')
                        c['evidence'].append(dict(url=site,kind='public_contacts_unavailable',checked_at=p.stamp()))
                if s['contact_filters_version']==2:
                    enrich_public_social_contacts(c,self.fetch,social_preview_cache,check=check,unavailable=(p.Blocked,p.Unavailable,OSError,ValueError))
                    check()
            def prepare_network(c):
                """Merge captured inventory, then bounded observed pagination."""
                from network_inventory import apply_inventory
                from discovery_links import observed_pagination
                chain=c.get('chain_id')
                if not chain or not str(chain).isdigit():
                    if s['include_moscow_region']: apply_inventory(c,[],settings=s)
                    return
                def merge(rows,url=None,checked_at=None):
                    evidence=[]
                    for v in rows:
                        if str((v.get('chain') or {}).get('id',''))!=str(chain): continue
                        b=dict(org_id=v['id'],chain_id=chain,address=v['address'],maps_url=p.maps_url(v),
                               source_url=v.get('source_url') or url,checked_at=v.get('checked_at') or checked_at,
                               status=v['status'],rating=v.get('rating'),reviews=v.get('reviews'),
                               site_present=bool(p.official_site(v)),promoted=v.get('promoted',False))
                        metrics=metrics_cache.get(v['id'])
                        if metrics and metrics.get('status')=='verified':
                            b.update(rating=metrics['rating'],reviews=metrics['reviews'],source_url=metrics['url'],checked_at=metrics['checked_at'])
                        evidence.append(b)
                    apply_inventory(c,evidence,settings=s)
                merge(list(observations.values()))
                pending=[]
                dates={d['url']:d.get('checked_at') for d in discovery}
                for url,data in list(sourcecache.items()):
                    if any(str((v.get('chain') or {}).get('id',''))==str(chain) for v in data['rows']):
                        merge(data['rows'],url,data.get('checked_at') or dates.get(url))
                        pending.extend(data.get('pagination',[]))
                pending.append(root+'search/'+quote(c['name'])+'/')
                visited=set(); attempted=0
                while pending:
                    check(); url=pending.pop(0)
                    if url in visited: continue
                    visited.add(url)
                    if url in sourcecache: data=sourcecache[url]
                    else:
                        if attempted>=5:
                            c['notes'].append('Перечисление сети частичное: лимит 5 публичных страниц подготовки')
                            break
                        attempted+=1
                        try:
                            text=page(url)
                            data=sourcecache.get(url) or dict(rows=parse_businesses(text,include_promoted=True),pagination=observed_pagination(text,url),checked_at=p.stamp())
                            sourcecache[url]=data
                            data.setdefault('checked_at',p.stamp())
                        except p.Blocked: raise
                        except p.Unavailable:
                            c['evidence'].append(dict(url=url,kind='network_count_unavailable',checked_at=p.stamp()))
                            continue
                    merge(data['rows'],url,data.get('checked_at') or dates.get(url))
                    pending.extend(data.get('pagination',[]))
                    publish(True)
                from yandex_branch_metrics import refresh_missing_branch_metrics
                refresh_missing_branch_metrics(c, fetch=page, check=check)
                c['notes'].append('Подтвержденный минимум филиалов, не точное число сети')
            def candidate_priority(r):
                # Scheduling only, never rejection. FIFO aging below bounds
                # uncertain fallback wait independently of newly arriving rows.
                # A trusted weak network seed is useful scheduling evidence,
                # not proof of branch count. The normal network qualification
                # still runs, and FIFO aging retains high/unknown seeds that
                # may expose a weak sibling.
                if needs_verification(r):return 1
                if s['ranges_mode'] and s['rating_enabled'] and not s['rating_min']<=r['rating']<=s['rating_max']:return 1
                c=candidate(r)
                network_gate=s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None)
                return 0 if ((not network_gate or bool(c['chain_id']))
                    and not point_reason(r,c)
                    and is_in_scope(r['address'],s['city'],s['include_moscow_region'])
                    and r['status'] in ('open','operating') and not already_known(c)
                    and not (s['hide_networks'] and c['chain_id'])) else 1
            def scheduled_candidates():
                nonlocal active_candidate,producer_busy
                if finish:
                    while True:
                        check()
                        admit()
                        producer_slot()
                        if not pendingcandidates:
                            if not frontier and frontier_initialized:break
                            queue_state['slots']=4
                            continue
                        # Every fourth pick is oldest-first, so newly discovered
                        # trusted rows cannot starve uncertain FIFO fallback.
                        index=0 if queue_state['picks']%4==3 else min(range(len(pendingcandidates)),key=lambda i:candidate_priority(pendingcandidates[i]))
                        active_candidate=pendingcandidates[index]
                        queue_state['picks']+=1
                        before=progress['fetched']
                        accepted_before=len(results)
                        yield active_candidate
                        seen.add('org:'+active_candidate['id'])
                        pendingcandidates.remove(active_candidate); active_candidate=None
                        # Successful zero-I/O accepts can finish the existing
                        # shortlist without unnecessary warm/cold-root requests.
                        if progress['fetched']==before and len(results)==accepted_before:queue_state['slots']+=1
                        if harvested:
                            admit(harvested); harvested.clear()
                        publish()
                    return
                batches=discoveries()
                if s['ranges_mode'] and s['until_target'] and len(niches)>1:
                    # Only initial roots are prefetched; qualify before extensions.
                    initial=[]
                    for _ in niches:
                        batch=next(batches,None)
                        if batch is None: break
                        initial.extend(batch)
                    import itertools
                    batches=itertools.chain([initial],batches)
                elif s['smart_search'] and not s['until_target']:
                    batches=[[r for batch in batches for r in batch]]
                for batch in batches:
                    if s['smart_search']: batch.sort(key=lambda r:point_reason(r,candidate(r)) is not None)
                    for row in batch:
                        yield row
                        while harvested:
                            extra=list(harvested); harvested.clear()
                            extra.sort(key=lambda r:point_reason(r,candidate(r)) is not None)
                            yield from extra
            def producer_slot():
                nonlocal producer_busy
                if not finish or producer_busy or not collection_active or len(results)>=s['limit']:return
                if candidate_tail or len(pendingcandidates)>=queue_capacity:return
                if pendingcandidates and queue_state['slots']<4:return
                producer_busy=True
                try:
                    next(discoveries(),None)
                    queue_state['slots']=0
                finally:producer_busy=False
            def enough_points():
                if s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None): return False
                count=0
                for r in observations.values():
                    c=candidate(r)
                    if not is_in_scope(r['address'],s['city'],s['include_moscow_region']) or r['status'] not in ('open','operating'): continue
                    if already_known(c) or s['hide_networks'] and c['chain_id'] or point_reason(r,c): continue
                    if s['phone_required'] and not c['phones']: continue
                    count+=1
                    if count>=s['limit']: return True
                return False
            collection_active=modern
            def qualified_candidates():
                nonlocal status,reason
                if pipeline:
                    yield from pipeline.pending()
                for r in (() if len(results)>=s['limit'] else scheduled_candidates()):
                    source=r['source_url']; discovery_checked_at=r['checked_at']
                    check(); reviewed(r); progress['stage']='filters'; publish()
                    c=candidate(r); chain=c['chain_id']
                    checks=[('other_city',not is_in_scope(r['address'],s['city'],s['include_moscow_region'])),('inactive_or_unverified',r['status'] not in ('open','operating')),('duplicate',c['key'] in seen),('already_known',already_known(c)),('hidden_network',s['hide_networks'] and bool(chain))]
                    rejection=next((code for code,failed in checks if failed),None)
                    seen.add(c['key'])
                    if not rejection and (finish or len(niches)>1) and chain and chain in accepted_chains: rejection='duplicate_chain'
                    if not rejection and not ((s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None)) and chain):
                        rejection=verify_metrics(r,c) or point_reason(r,c)
                    if rejection: reject(rejection,c); continue
                    if (s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None)):
                        if not chain or chain in accepted_chains:
                            reject('chain_unproven' if not chain else 'duplicate_chain',c); continue
                        progress['stage']='network_verification'
                        pooled=scoped_network(list(observations.values()),chain,s['city'],s['include_moscow_region'])
                        if s['until_target'] and chain not in chain_cache and s['branches_max'] is None and len(pooled)>=s['branches_min']:
                            chain_cache[chain]=(pooled,pooled[0]['source_url'],pooled[0]['checked_at'])
                        if chain not in chain_cache:
                            network_url=root+'search/'+quote(r['name'])+'/'
                            if network_url not in network_sources:
                                network_sources[network_url]=None
                                try:
                                    network_sources[network_url]=copy.deepcopy(sourcecache[network_url]['rows']) if finish and network_url in sourcecache else parse_businesses(page(network_url),include_promoted=True)
                                except p.Blocked:
                                    raise
                                except p.Unavailable:
                                    limitations.append('Публичная проверка сети недоступна; сеть не подтверждена, повторов нет')
                            observed=network_sources[network_url]
                            if observed is not None: harvest(observed,network_url,p.stamp(),r.get('query_niche',s['query']))
                            verified=[] if observed is None else scoped_network(observed,chain,s['city'],s['include_moscow_region'])
                            chain_cache[chain]=(verified,network_url,p.stamp())
                        verified,network_url,network_checked_at=chain_cache[chain]
                        combined={v['id']:v for v in [v|dict(source_url=network_url,checked_at=network_checked_at) for v in verified]+list(observations.values())}
                        network=scoped_network(list(combined.values()),chain,s['city'],s['include_moscow_region']) if (verified or s['until_target']) else []
                        if s['branches_max'] is not None:
                            # SSR enumeration establishes only a lower bound, never
                            # completeness. There is no documented upper proof here.
                            reject('branches_above_max' if len(network)>s['branches_max'] else 'branches_upper_unverified',c); continue
                        if len(network)<s['branches_min']:
                                                reject('branches_below_min',c); continue
                        # The seed is only discovery. Qualify one actual observed branch,
                        # keeping its identity, fields and observation provenance together.
                        choices=[r]+[v for v in network if v['id']!=r['id']]
                        if finish and modern:
                            # A seed is not a veto of its siblings. Try a fully
                            # observed eligible branch before paying for sparse
                            # detail cards; retain every uncertain fallback.
                            choices.sort(key=lambda v: not (not needs_verification(v)
                                and not point_reason(v,candidate(v))))
                        selected=None
                        for v in choices:
                            check(); reviewed(v); option=candidate(v)
                            if already_known(option) or any(x['key']==option['key'] for x in results): continue
                            if not is_in_scope(v['address'],s['city'],s['include_moscow_region']) or v['status'] not in ('open','operating'): continue
                            unverified=verify_metrics(v,option)
                            if unverified:
                                reject(unverified,option); continue
                            if point_reason(v,option): continue
                            if not pipeline and (filtered_contacts or not modern and any(s[k] for k in ('phone_required','telegram_required','whatsapp_required','email_required'))):
                                enrich(option)
                                failed=contact_reason(option)
                                if failed:
                                    reject(failed,option); continue
                            selected=option; break
                        if selected is None:
                            reject('no_matching_branch',c); continue
                        c=selected
                        c.update(branches_min=len(network),branches_exact=False,branch_scope='city',rating_scope='selected_branch',branch_evidence=[dict(org_id=v['id'],chain_id=chain,address=v['address'],maps_url=p.maps_url(v),source_url=v['source_url'],status=v['status'],rating=v.get('rating'),reviews=v.get('reviews'),promoted=v.get('promoted',False),checked_at=v['checked_at']) for v in network])
                        from network_counts import apply_count_evidence
                        apply_count_evidence(c,settings=s)
                        c['evidence'].append(dict(url=network_url,kind='chain_matching_unique_addresses_minimum',checked_at=network_checked_at))
                        c['notes']+=['Подтвержденный минимум филиалов, не точное число сети','Рейтинг относится к выбранной слабой точке']
                    if s['branches_enabled'] and s['branches_min']==1 and s['branches_max'] is None:
                        # The current active city card proves existence, not the
                        # size of a chain (and missing chain never proves singleton).
                        c.update(branches_min=1,branches_exact=False,branch_scope='city',branches_display=f"≥1 · {s['city']} (минимум; точно неизвестно)")
                    if s['include_moscow_region']:
                        from network_inventory import apply_inventory
                        apply_inventory(c,[],settings=s)
                    if pipeline:
                        yield c
                        continue
                    if filtered_contacts:
                        enrich(c)
                        c['preparation_status']='partial' if any(e['kind']=='public_contacts_unavailable' for e in c['evidence']) else 'ready'
                    elif modern:
                        c['preparation_status']='pending'
                        c['registration_status']='pending'
                    else:
                        enrich(c)
                    failed=contact_reason(c)
                    if failed: reject(failed,c); continue
                    if chain and (finish or len(niches)>1 or s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None)): accepted_chains.add(chain)
                    results.append(c); progress['accepted']=len(results); publish(True)
                    if len(results)>=s['limit']: status='completed'; reason='limit_reached'; break
            def prepare_owned(c,fetch,persist):
                from contact_preparation import drain_contacts
                def owned_check():
                    if cancel.is_set() or pipeline.halt.is_set():raise p.Stopped('cancelled or target reached')
                drain_contacts(c,fetch=fetch,check=owned_check,clock=self.clock,persist=persist)
                c['preparation_status']='ready' if c['contact_preparation']['complete'] else 'partial'
                c['preparation_outcome']='completed' if c['contact_preparation']['complete'] else 'unavailable'
            def pump_discovery():
                # Preparation backpressure may stop qualification, never discovery
                # while the existing bounded raw queue still has room.
                queue_state['slots']=4
                producer_slot()
            def admit_prepared(c):
                check()
                if any(x['key']==c['key'] for x in results):return 'duplicate'
                chain=c.get('chain_id')
                failed='duplicate_chain' if chain and chain in accepted_chains else contact_reason(c)
                if failed and c.get('contact_preparation',{}).get('complete') is False and failed!='duplicate_chain':failed='contact_unavailable'
                if failed:reject(failed,c);return failed
                if chain:accepted_chains.add(chain)
                results.append(c);progress['accepted']=len(results)
                return None
            try:
                if pipeline:
                    pipeline.run(qualified_candidates(),prepare=prepare_owned,admit=admit_prepared,
                                 full=lambda:len(results)>=s['limit'],check=check,publish=publish,pump=pump_discovery)
                else:
                    for _ in qualified_candidates():pass
            except CollectionBudget:
                reason='collection_budget'
            except SearchCap:
                if not modern: raise
                reason='discovery_cap'
            if len(results)>=s['limit']: status='completed'; reason='limit_reached'
            collection_active=False
            if modern:
                collection_reason=reason
                preparation_start=self.clock()
                progress['preparation_started_at']=p.stamp()
                collecting=False
                progress['stage']='preparing'; publish(True)
                # Gather optional network facts for the whole shortlist before
                # websites, so a point filter being off never hides known counts.
                for c in results:
                    check(); prepare_network(c); publish(True)
                for c in results:
                    check()
                    if pipeline:
                        original=next((r for r in restored.get('acceptedresults',[]) if r['key']==c['key']),None)
                        from contact_preparation import preparation_remaining
                        retry_original=resume is not None and original is not None and preparation_remaining(original)>0
                        if 'contact_preparation' not in c or retry_original:
                            prepare_owned(c,pipeline.transport.get,lambda:publish(True))
                        publish(True)
                        continue
                    from contact_preparation import preparation_remaining
                    if c.get('preparation_status') in ('ready','partial') and not preparation_remaining(c):
                        c.setdefault('preparation_outcome','unavailable' if c['preparation_status']=='partial' else 'completed')
                        continue
                    enrich(c)
                    c['preparation_status']='partial' if c.get('contact_preparation',{}).get('complete') is False or any(e['kind'] in ('public_contacts_unavailable','network_count_unavailable') for e in c['evidence']) else 'ready'
                    c['preparation_outcome']='unavailable' if c['preparation_status']=='partial' else 'completed'
                    publish(True)
                if collection_summary()['pending'] or collection_summary()['limited']:
                    status='partial';reason='preparation_incomplete'
        except p.BudgetExpired:
            reason='preparation_budget' if modern and preparation_start is not None else 'deadline'
            status='partial'
        except SearchCap: reason='discovery_cap'; status='partial'
        except p.Stopped: reason='cancelled'; status='cancelled'
        except p.Unavailable as exc:
            reason='source_unavailable'; status='partial' if results else 'failed'; errors.append(dict(error=str(exc)[:400])); limitations.append(str(exc)[:400])
        for report in discovery:
            if report['status']=='requesting':
                report.update(status=reason,checked_at=p.stamp(),error=reason)
        if modern and collection_reason is None: collection_reason=reason
        collecting=False
        progress['stage']='finished'; progress['accepted']=len(results)
        publish(True)
        return dict(**({'checkpoint':checkpoint()} if finish else {}),status=status,progress=progress,results=results,errors=errors,summary=dict(reason=reason,accepted=len(results),requested=s['limit'],shortfall=max(0,s['limit']-len(results)),discovery=discovery,rejection_counts=rejection_counts,rejected_samples=rejected_samples,limitations=list(dict.fromkeys(limitations)),**(preparation_summary() if modern else {})))