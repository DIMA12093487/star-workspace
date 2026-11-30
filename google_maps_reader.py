"""Read-only public Google Maps. Limited listings are never a city census."""
import copy
from search_checkpoint import saved_settings_match
import json
import re
import time
import hashlib
import random
from concurrent.futures import ThreadPoolExecutor
from threading import Event

# Separate from the catalog identity: old fixed-order jobs never adopt this policy.
CATEGORY_SCHEDULER = 'google-category-accepted-ring-v1'
DIRECT_ACQUISITION = 'google-direct-public-batch-first-v1'


def direct_reference(row):
    """New-mode only: derived canonical CID reference, NEVER an observed link."""
    from google_maps_batch import FID
    fid=row.get('google_feature_id')
    if not isinstance(fid,str) or not FID.fullmatch(fid):return None
    cid=str(int(fid.split(':')[1],16))
    if not 0<int(cid)<2**64:return None
    url='https://www.google.com/maps?cid='+cid
    if (row.get('maps_url')!=url or row.get('maps_url_provenance')!='DERIVED'
        or any(row.get(k)!=v for k,v in dict(key='google:'+cid,google_cid=cid,google_place_id=cid).items())):return None
    return dict(key='google:'+cid,google_cid=cid,google_place_id=cid,google_feature_id=fid,maps_url=url,maps_url_provenance='DERIVED')
from itertools import count
from pathlib import Path
from urllib.parse import quote, urlparse
from bs4 import BeautifulSoup
import maps_reader as m
from maps_pacing import MapsPacing

# Sticky process-wide Google source gate; never reset on job/resume.
_GOOGLE_PUBLIC_GATE=MapsPacing(minimum=.7)


class TransientUnavailable(m.p.Unavailable):
    """Retryable transport failure, never a parser/auth/protection failure."""


class SearchReadinessTimeout(TransientUnavailable):
    """A loaded, unchallenged search document did not expose place links."""


class SpeculationTimeout(TransientUnavailable):
    """Optional budget expired; the unconsumed seed retains its full fallback."""


class DetailReadinessTimeout(TransientUnavailable):
    """A detail identity/readiness check timed out without a source challenge."""


class DetailFactsConflict(m.p.Unavailable):
    """One observed detail disagrees with accepted facts; never merge it."""
    def __init__(self,seed,row):
        super().__init__('Google: публичные факты и карточка конфликтуют')
        self.conflicts={field:dict(accepted=seed.get(field),observed=row.get(field))
            for field in ('name','address') if m.p.norm(seed.get(field,''))!=m.p.norm(row.get(field,''))}


def transport_failure(exc):
    # Classify transport exceptions, not arbitrary application error messages.
    import socket
    transient=isinstance(exc,(TimeoutError,ConnectionError,socket.gaierror))
    if type(exc).__module__.startswith('playwright.'):
        transient=type(exc).__name__=='TimeoutError' or any(code in str(exc) for code in (
            'net::ERR_NAME_NOT_RESOLVED','net::ERR_CONNECTION_RESET',
            'net::ERR_CONNECTION_CLOSED','net::ERR_CONNECTION_TIMED_OUT','net::ERR_TIMED_OUT'))
    return (TransientUnavailable if transient else m.p.Unavailable)('Google: временная ошибка соединения' if transient else 'Google: браузер недоступен')


def feed_metrics(anchor, key):
    """Only a single-place, non-nested visible feed article owns its metrics.

    Unknown layout, conflicting labels and advertisements fail open to detail.
    Never borrow page-wide/recommendation metrics or infer zero from absence.
    """
    card=anchor.find_parent(attrs={'role':'article'})
    if card is None or card.find_parent(attrs={'role':'feed'}) is None:return None
    if card.find_parent(attrs={'role':'article'}) or card.select('[role="article"]'):return None
    links=card.select('a[href*="/maps/place/"]')
    if len(links)!=1 or links[0] is not anchor:return None
    nodes=[card]+list(card.parents)+list(card.descendants)
    for node in nodes:
        if getattr(node,'name',None) in ('template','noscript','script','style'):return None
        if not getattr(node,'attrs',None):continue
        style=re.sub(r'\s+','',node.get('style','').lower())
        if node.has_attr('hidden') or node.get('aria-hidden')=='true' or 'display:none' in style or 'visibility:hidden' in style:
            # Google hides the redundant numeric text inside its visible rating.
            if node is card or node is anchor or node.select('[aria-label]') or node.has_attr('aria-label'):return None
        if any(attr=='data-ad' or attr.startswith('data-ad-') or attr.startswith('data-sponsored') for attr in node.attrs):return None
    if re.search(r'\b(?:реклама|sponsored|advertisement)\b',card.get_text(' ',strip=True)+' '+' '.join(n.get('aria-label','') for n in card.select('[aria-label]')),re.I):return None
    ratings=[];reviews=[];unrated=False
    for node in card.select('[aria-label]'):
        label=node['aria-label'].strip()
        match=re.fullmatch(r'([1-5](?:[.,]\d)?)\s*(?:-звездочные|stars?)',label,re.I)
        if match and node.get('role')=='img':
            value=float(match[1].replace(',','.'))
            if 0<value<=5:ratings.append(value)
        match=re.fullmatch(r'([0-9]+|[1-9][0-9]{0,2}(?:[ \u00a0\u202f][0-9]{3})+)\s+(?:отзыв(?:а|ов)?|reviews?)',label,re.I)
        if not match:
            match=re.fullmatch(r'([1-9][0-9]{0,2}(?:,[0-9]{3})+)\s+reviews?',label,re.I)
        if match:reviews.append(int(re.sub(r'[^0-9]','',match[1])))
        if re.fullmatch(r'нет (?:отзывов|оценки|оценок)|no reviews|not rated',label,re.I):unrated=True
    # Ambiguous/conflicting declarations are not evidence, even if equal.
    if len(ratings)>1 or len(reviews)>1 or (ratings and unrated):return None
    if not ratings and not reviews and not unrated:return None
    return dict(version=1,key=key,rating=ratings[0] if ratings else None,reviews=reviews[0] if reviews else None,rating_status='observed' if ratings else 'unrated' if unrated else 'unknown',source='visible_feed_article')


def metric_rejection(row, settings, *, known_only=False):
    """Share metric semantics; unknown facts cannot justify skipping detail."""
    s=settings
    if known_only and ((s['rating_enabled'] and row['rating'] is None)
                       or (s['reviews_enabled'] and row['reviews'] is None)):
        return None
    metrics=[]
    if s['rating_enabled']:
        metrics.append(('rating_unknown' if row['rating'] is None else 'rating_filter',(s['include_unrated'] and row['rating_status']=='unrated') if row['rating'] is None else s['rating_min']<=row['rating']<=s['rating_max']))
    if s['reviews_enabled']:
        metrics.append(('reviews_unknown' if row['reviews'] is None else 'reviews_filter',row['reviews'] is not None and row['reviews']>=s['reviews_min'] and (not s['reviews_max_enabled'] or row['reviews']<=s['reviews_max'])))
    if metrics and not (any(ok for _,ok in metrics) if s['weak_match']=='any' else all(ok for _,ok in metrics)):
        return next(why for why,ok in metrics if not ok)
    return None


def feed_rejection(seed, settings):
    """Three-valued enabled filter proof: unknown can never prove failure."""
    metric=seed.get('feed_metrics')
    if not isinstance(metric,dict) or metric.get('version')!=1 or metric.get('key')!=seed['key'] or metric.get('source')!='visible_feed_article':return None
    rating=metric.get('rating');reviews=metric.get('reviews');status=metric.get('rating_status')
    if rating is not None and (type(rating) not in (int,float) or not 0<rating<=5):return None
    if reviews is not None and (type(reviews) is not int or reviews<0):return None
    if status not in ('observed','unrated','unknown') or (rating is not None)!=(status=='observed'):return None
    metrics=[]
    if settings['rating_enabled']:
        ok=(settings['rating_min']<=rating<=settings['rating_max']) if rating is not None else (settings['include_unrated'] if status=='unrated' else None)
        metrics.append(('rating_filter',ok))
    if settings['reviews_enabled']:
        ok=None if reviews is None else reviews>=settings['reviews_min'] and (not settings['reviews_max_enabled'] or reviews<=settings['reviews_max'])
        metrics.append(('reviews_filter',ok))
    failed=[why for why,ok in metrics if ok is False]
    if failed and (settings['weak_match']=='all' or all(ok is False for _,ok in metrics)):return failed[0]
    return None


def parse_search(text):
    soup=BeautifulSoup(text,'html.parser'); rows=[]; seen=set()
    for a in soup.select('a[href]'):
        url=a.get('href','')
        try:u=urlparse(url)
        except ValueError:continue
        if u.scheme!='https' or u.hostname not in ('www.google.com','maps.google.com') or u.username is not None or u.password is not None or u.port not in (None,443) or not u.path.startswith('/maps/place/'): continue
        match=re.search(r'!1s(0x[0-9a-f]+:0x[0-9a-f]+)',url)
        if not match: continue
        fid=match[1]; cid=str(int(fid.split(':')[1],16)); key='google:'+cid
        if key in seen: continue
        seen.add(key); row=dict(key=key,google_place_id=cid,google_cid=cid,google_feature_id=fid,maps_url=url)
        metric=feed_metrics(a,key)
        if metric is not None:row['feed_metrics']=metric
        rows.append(row)
    return rows


def detail_scope(text):
    """Observed Google main/header ownership; flat extracts remain supported."""
    soup=BeautifulSoup(text,'html.parser')
    mains=soup.select('[role="main"]')
    if mains:
        matches=[]
        for main in mains:
            title=main.get('aria-label','').strip()
            headings=[h for h in main.select('h1') if h.get_text(' ',strip=True)==title]
            if title and len(headings)==1:matches.append((main,headings[0]))
        if len(matches)!=1:raise m.p.Unavailable('Google: основная карточка не подтверждена')
        main,h=matches[0]
        header=h.find_parent(class_='TIHn2')
        # Unknown header layout yields no metrics, never recommendation labels.
        metric=header if header is not None and main in header.parents else h
    else:
        # Sanitized flat fixture/extract: reject nested/ambiguous headings.
        headings=soup.select('h1')
        if len(headings)!=1 or headings[0].parent.name not in ('html','body','[document]'):
            raise m.p.Unavailable('Google: основная карточка не подтверждена')
        h=headings[0];main=soup;metric=soup
    for node in list(main.select('section,[role="feed"],[role="article"],script,style,template,noscript,[hidden],[aria-hidden="true"]')):
        if node is h or h in node.descendants:continue
        node.decompose()
    return main,h,metric


def parse_detail(text,seed):
    soup,h,metric_scope=detail_scope(text)
    row=dict(seed,source='google',name=h.get_text(' ',strip=True),address='',rating=None,reviews=None,site=None,phones=[],emails=[],telegram=[],whatsapp=[],vk=[],categories=[],notes=[],evidence=[],checked_at=m.p.stamp(),branches_min=1,branches_exact=False,branch_scope='city',branches_display='Найдено 1',preparation_status='ready')
    for e in soup.select('[data-item-id]'):
        ident=e.get('data-item-id',''); label=e.get('aria-label','')
        if ident=='address': row['address']=re.sub(r'^(?:Адрес|Address):\s*','',label).strip() or e.get_text(' ',strip=True)
        elif ident=='authority': row['site']=m.advertised_site({'site':e.get('href')})
        elif ident.startswith('phone:tel:'):
            raw=ident[len('phone:tel:'):]
            number=m.p.phone(raw) if not re.search(r'[^+\d\s().-]',raw) else None
            if number:row['phones'].append(number)
    row['categories']=list(dict.fromkeys(e.get_text(' ',strip=True) for e in soup.select('button[jsaction$=".category"]') if e.get_text(' ',strip=True)))
    ratings=[];reviews=[]
    for e in metric_scope.select('[aria-label]'):
        label=e.get('aria-label','').strip()
        metric=re.fullmatch(r'([1-5](?:[.,]\d)?)\s*(?:-звездочные|stars?)',label,re.I)
        if metric and 0<float(metric[1].replace(',','.'))<=5:ratings.append(float(metric[1].replace(',','.')))
        count=re.fullmatch(r'([0-9]+|[1-9][0-9]{0,2}(?:[ \u00a0\u202f][0-9]{3})+)\s+(?:отзыв(?:а|ов)?|reviews?)',label,re.I)
        if not count:count=re.fullmatch(r'([1-9][0-9]{0,2}(?:,[0-9]{3})+)\s+reviews?',label,re.I)
        if count:reviews.append(int(re.sub(r'\D','',count[1])))
    row['rating']=ratings[0] if len(ratings)==1 else None
    row['reviews']=reviews[0] if len(reviews)==1 else None
    row['rating_status']='observed' if row['rating'] is not None else ('unrated' if re.search(r'нет (?:отзывов|оценки|оценок)|no reviews|not rated',metric_scope.get_text(' ',strip=True)+' '+' '.join(e.get('aria-label','') for e in metric_scope.select('[aria-label]')),re.I) else 'unknown')
    if row['rating_status']=='unrated' and row['reviews'] is None:row['reviews']=0
    row['evidence']=[dict(url=seed['maps_url'],kind='google_public_detail',checked_at=row['checked_at'])]
    return row


def category_conflict(row, settings):
    queries=m.effective_queries(settings)
    furniture=any(re.search(r'мебел|кухни\s+на\s+заказ',q,re.I) for q in queries) and all(re.search(r'мебел|кухн|шкаф|гардероб',q,re.I) for q in queries)
    categories=' '.join(row.get('categories',[]))
    return bool(furniture and re.search(r'\b(?:кафе|ресторан\w*|пиццери\w*|столовая|бар)\b',categories,re.I) and not re.search(r'мебел|кухонн\w*\s+гарнитур|шкаф|гардероб',categories,re.I))


class PublicBrowserTransport:
    """Installed Chrome; optional dedicated authenticated profile, never a user profile."""
    def __init__(self,evidence_dir=None,*,profile_dir=None,headless=True,hide_owned_window=False,enable_public_batch=False):
        if type(enable_public_batch) is not bool:raise ValueError("Invalid public batch opt-in")
        self.enable_public_batch=enable_public_batch
        if type(headless) is not bool:raise ValueError('Google: некорректный режим браузера')
        if type(hide_owned_window) is not bool:raise ValueError('Google: некорректный режим окна')
        if hide_owned_window and (headless or profile_dir is None):raise ValueError('Google: скрытие требует обычный браузер и отдельный профиль')
        self.hide_owned_window=hide_owned_window
        self._window_native=None;self._window_owner=None
        self.headless=headless
        self.profile_dir=Path(profile_dir) if profile_dir is not None else None
        self.http=m.SafeHTTP(evidence_dir=evidence_dir)
        self.pw=None;self.browser=None;self.page=None;self.last=0
        self.evidence_dir=Path(evidence_dir) if evidence_dir else None
        self.should_stop=lambda:False
        # Standalone/bounded callers retain a finite feed wall budget. Target
        # jobs disable only this overall timer, not navigation/request timeouts.
        self.search_budget_seconds=600
        self.search_diagnostics=[]
        self.session_verified=False
        self.source_blocked=False
        self._search_prefetch=None
        # Ephemeral only: never trust/restore structured facts from checkpoints.
        self._structured={}
        self.public_batch_settings=None
        self.direct_public_first=False
        self.public_batch_queue_query=None
        self._batch_rows={};self._batch_links={};self._batch_own={};self._batch_query=None;self._batch_attempted=False
        self.public_batch_diagnostics=dict(google_public_batch_requests=0,google_public_batch_rows=0,google_public_batch_detail_avoided=0,google_public_batch_fallback=0)
        self._structured_links={}
        self._structured_conflicts=set()
        self.structured_diagnostics=dict(objects=0,complete=0,hits=0,misses=0,conflicts=0)
        self.session_health_callback=lambda connected:None
        self.speculation_deadline=None
        self.soft_search_readiness=False
        self._soft_deferred=set()
        self.stage_timings={}  # fixed aggregate keys, no unbounded event trace

    def _hide_collection_window(self):
        if self.hide_owned_window:
            self._window_owner=self._window_native.hide_owned_windows(self.profile_dir,self._window_owner)

    def _record_stage(self,stage,started):
        elapsed=max(0,time.monotonic()-started)
        stats=self.stage_timings.setdefault(stage,dict(count=0,total_seconds=0,max_seconds=0))
        stats['count']+=1
        stats['total_seconds']=round(stats['total_seconds']+elapsed,4)
        stats['max_seconds']=round(max(stats['max_seconds'],elapsed),4)

    def _wait_budget(self,normal_ms):
        if self.speculation_deadline is None:return normal_ms
        remaining=int((self.speculation_deadline-time.monotonic())*1000)
        if remaining<=0:raise SpeculationTimeout('Google: дополнительное ожидание отложено')
        return min(normal_ms,remaining)

    def _remember_structured(self, objects):
        from google_maps_structured import facts
        counts={}
        for obj in objects:
            fid=obj[10] if isinstance(obj,list) and len(obj)>10 else None
            if isinstance(fid,str):counts[fid]=counts.get(fid,0)+1
        for obj in objects:
            self.structured_diagnostics['objects']+=1
            fact=facts(obj)
            if fact is None:
                fid=obj[10] if isinstance(obj,list) and len(obj)>10 else None
                if isinstance(fid,str) and fid in self._structured:
                    self._structured.pop(fid,None)
                    if len(self._structured_conflicts)<256:self._structured_conflicts.add(fid)
                continue
            fid=fact['fid']
            if counts.get(fid)!=1:
                self._structured.pop(fid,None)
                if len(self._structured_conflicts)<256:self._structured_conflicts.add(fid)
                continue
            if fid in self._structured_conflicts:continue
            if fid in self._structured and self._structured[fid]!=fact:
                self._structured.pop(fid,None)
                if len(self._structured_conflicts)<256:self._structured_conflicts.add(fid)
                self.structured_diagnostics['conflicts']+=1
                continue
            if len(self._structured)>=256 and fid not in self._structured:continue
            self._structured[fid]=fact
            self.structured_diagnostics['complete']+=1

    def _observe_structured(self,response):
        # Observe only already-loaded ordinary public search responses. No RPC,
        # private endpoint, additional request, or arbitrary JSON traversal.
        try:
            parsed=urlparse(response.url)
            if (response.status!=200 or parsed.scheme!='https'
                or parsed.hostname not in ('www.google.com','maps.google.com')
                or not (parsed.path in ('/search','/maps/search') or parsed.path.startswith('/maps/search/'))
                or int(response.headers.get('content-length','0') or '0')>4_000_000):return
            from google_maps_structured import businesses
            self._remember_structured(businesses(response.text()))
        except Exception:
            # Optional decode failure never changes source-health guards.
            return

    def _load_public_batch(self):
        """One fresh coordinator-owned request per successfully loaded search."""
        if not self.enable_public_batch or self._batch_attempted or not self._batch_query:return
        self.check_search_prefetch()
        if self._search_prefetch is not None or self.should_stop() or self.speculation_deadline is not None:return
        self._batch_attempted=True
        from google_maps_batch import PublicBatchTransport, BatchBlocked, BatchUnavailable
        import os
        scratch=os.environ.get('TMPDIR')
        if not scratch or not Path(scratch).is_dir():return
        try:
            client=PublicBatchTransport(source_gate=_GOOGLE_PUBLIC_GATE,scratch_dir=scratch)
            self.public_batch_diagnostics['google_public_batch_requests']+=1
            result=client.fetch(self._batch_query,should_stop=self.should_stop)
        except BatchBlocked as exc:
            self.source_blocked=True
            raise m.p.Blocked(str(exc)) from exc
        except (BatchUnavailable,OSError,ValueError,UnicodeError):return
        if self.should_stop():return
        self._batch_rows={r['fid']:r for r in result['rows'][:20]}
        self.public_batch_diagnostics['google_public_batch_rows']+=len(self._batch_rows)

    def _public_batch_row(self,seed):
        from google_maps_batch import observed_link
        from urllib.parse import unquote_plus
        self.check_search_prefetch()
        if self.should_stop():return None
        def fallback():
            self.public_batch_diagnostics['google_public_batch_fallback']+=1
            return None
        fid=seed.get('google_feature_id')
        # Speculative discovery deliberately skips HTTP. On the ordinary turn,
        # load only its still-current query and exact observed feed identity.
        if (not self._batch_attempted and self.speculation_deadline is None
            and self._batch_query and self.public_batch_queue_query==self._batch_query
            and self._batch_links.get(fid)==seed.get('maps_url')
            and observed_link(fid,seed.get('maps_url',''))):
            self._load_public_batch()
        fact=self._batch_rows.get(fid)
        if not fact or fact['conflict'] or self._batch_links.get(fid)!=seed.get('maps_url'):return fallback()
        if not observed_link(fid,seed['maps_url']):return fallback()
        parsed=parse_search('<a href="'+seed['maps_url'].replace('"','&quot;')+'"></a>')
        if not parsed or any(parsed[0][k]!=seed.get(k) for k in ('key','google_cid','google_place_id','google_feature_id')):return fallback()
        if any(fact[k] is None for k in ('rating','reviews','categories','phones','site')) or fact['rating']<=0 or fact['reviews']<=0:return fallback()
        name=unquote_plus(urlparse(seed['maps_url']).path.split('/place/',1)[1].split('/')[0])
        if m.p.norm(name)!=m.p.norm(fact['name']):return fallback()
        if any(seed.get(k) and m.p.norm(seed[k])!=m.p.norm(fact[k]) for k in ('name','address')):return fallback()
        own=self._batch_own.get(fid,{})
        if own.get('ambiguous') or any(own.get(k) and m.p.norm(own[k])!=m.p.norm(fact[k]) for k in ('name','address')):return fallback()
        metric=seed.get('feed_metrics',{})
        if metric.get('rating_status')=='unrated' or any(metric.get(k) is not None and metric[k]!=fact[k] for k in ('rating','reviews')):return fallback()
        site=m.advertised_site({'site':fact['site']['url']});phones=[m.p.phone(p) for p in fact['phones']]
        if not site or not all(phones):return fallback()
        row=dict(seed,source='google',name=fact['name'],address=fact['address'],rating=fact['rating'],reviews=fact['reviews'],rating_status='observed',site=site,phones=list(dict.fromkeys(phones)),emails=[],telegram=[],whatsapp=[],vk=[],categories=fact['categories'][:],notes=[],evidence=[],checked_at=m.p.stamp(),branches_min=1,branches_exact=False,branch_scope='city',branches_display='Найдено 1',preparation_status='ready')
        row['evidence']=[dict(url=seed['maps_url'],kind='google_public_batch_feed_join',checked_at=row['checked_at'])]
        row['google_detail_avoided']=True
        self.public_batch_diagnostics['google_public_batch_detail_avoided']+=1
        return row

    def _direct_query(self,url):
        from urllib.parse import unquote
        s=self.public_batch_settings
        u=urlparse(url)
        if not s or m.p.norm(s['city'])!='москва' or s['include_moscow_region']:return None
        if u.scheme!='https' or u.netloc!='www.google.com' or not u.path.startswith('/maps/search/'):return None
        query=unquote(u.path[len('/maps/search/'):].rstrip('/'))
        return query if query.endswith(' в городе '+s['city']+' Россия') and 1<=len(query)<=200 else None

    def _direct_batch(self,query):
        # Ephemeral, one bounded batch. Deferred identities are durable; their
        # facts are fetched fresh if this cache has moved to another category.
        if self._batch_query!=query:
            self._batch_query=query;self._batch_rows={};self._batch_attempted=False
        self._load_public_batch()
        return self._batch_rows

    def _direct_row(self,seed):
        if direct_reference(seed) is None:return None
        query=self.public_batch_queue_query
        if not query:return None
        fact=self._direct_batch(query).get(seed['google_feature_id'])
        def fallback():
            self.public_batch_diagnostics['google_public_batch_fallback']+=1
            return None
        if not fact or fact['conflict'] or not fact['name'] or not fact['address']:return fallback()
        s=self.public_batch_settings
        # Only enabled qualifications require own metrics during collection.
        # Zero remains on the ordinary browser path when that filter is enabled.
        if s['rating_enabled'] and (fact['rating'] is None or fact['rating']<=0):return fallback()
        if s['reviews_enabled'] and (fact['reviews'] is None or fact['reviews']<=0):return fallback()
        # The actual conflict predicate can only matter for furniture queries.
        if fact['categories'] is None and category_conflict({'categories':['кафе']},s):return fallback()
        # Unknown site is NOT absence; any enabled site filter needs detail.
        site=m.advertised_site({'site':fact['site']['url']}) if fact['site'] else None
        phones=[m.p.phone(p) for p in fact['phones']] if fact['phones'] else []
        if fact['site'] and not site or phones and not all(phones):return fallback()
        if s['site_enabled'] and not site:return fallback()
        if s['hide_networks'] or s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None):return fallback()
        # Missing metrics never imply no reviews. A numeric zero rating alone
        # is not an explicit unrated declaration; ordinary detail may stay unknown.
        rating=fact['rating'] if fact['rating'] is not None and fact['rating']>0 else None
        row=dict(seed,source='google',name=fact['name'],address=fact['address'],rating=rating,reviews=fact['reviews'],rating_status='observed' if rating is not None else 'unknown',site=site,phones=list(dict.fromkeys(phones)),emails=[],telegram=[],whatsapp=[],vk=[],categories=(fact['categories'] or [])[:],notes=[],evidence=[],checked_at=m.p.stamp(),branches_min=1,branches_exact=False,branch_scope='city',branches_display='Найдено 1',preparation_status='pending')
        row['google_maps_detail_pending']=not site or not phones or rating is None or fact['reviews'] is None or fact['categories'] is None
        if not row['google_maps_detail_pending']:row['preparation_status']='ready'
        row['google_public_query']=query
        row['evidence']=[dict(url=seed['maps_url'],kind='google_direct_public_batch',reference_provenance='DERIVED',query=query,fields=copy.deepcopy(fact['provenance']),checked_at=row['checked_at'])]
        row['google_detail_avoided']=True
        self.public_batch_diagnostics['google_public_batch_detail_avoided']+=1
        return row

    def observed_detail_seed(self,seed,query):
        """Resolve only an exact observed FID; never loosen browser readiness."""
        from urllib.parse import quote
        # A broad category feed can omit a direct-batch company from its first
        # viewport. Resolve accepted rows by their own name/address, while the
        # exact FID remains the sole identity gate. Never substitute a neighbor.
        if seed.get('name') and seed.get('address'):
            query=seed['name']+' '+seed['address']
        url='https://www.google.com/maps/search/'+quote(query,safe='')+'/?hl=ru'
        def actual_seed():
            # Read the page selected by search=True, never the unrelated detail
            # tab. A CID reference alone is not observed identity evidence.
            actual=getattr(self.search_page,'url','')
            for observed in parse_search('<a href="'+actual.replace('"','&quot;')+'"></a>'):
                if observed['google_feature_id']==seed['google_feature_id']:
                    return observed
        try:
            try:
                self._navigate(url,search=True)
            except SearchReadinessTimeout:
                # Exact-company searches can open a detail instead of a feed.
                observed=actual_seed()
                if observed is not None:return observed
                raise
            for text in self._feed_batches(self.search_page,max_scrolls=12):
                for observed in parse_search(text):
                    if observed['google_feature_id']==seed['google_feature_id']:
                        return observed
            raise DetailReadinessTimeout('Google: точная карточка из публичной порции не найдена в ленте')
        except (SearchReadinessTimeout,DetailReadinessTimeout):
            reference=direct_reference(seed)
            if reference is None:raise
            # One guarded public CID navigation only after ordinary resolution
            # fails. Keep DERIVED until the actual URL exposes the FULL FID.
            # search=True intentionally avoids detail readiness against a CID
            # URL lacking an observed FID; the caller fetches the canonical URL
            # through unchanged ordinary detail readiness/extraction afterwards.
            try:
                # Stored DERIVED references use /maps?cid=, but navigation
                # requires the public /maps/ route. Adapt only this validated
                # reference; keep the saved URL and all URL guards unchanged.
                self._navigate('https://www.google.com/maps/?cid='+reference['google_cid'],search=True)
            except (SearchReadinessTimeout,DetailReadinessTimeout):
                observed=actual_seed()
                if observed is not None:return observed
                observed=self._share_observed_seed(seed,actual_seed)
                if observed is not None:return observed
                raise
            observed=actual_seed()
            if observed is not None:return observed
            observed=self._share_observed_seed(seed,actual_seed)
            if observed is not None:return observed
            raise DetailReadinessTimeout('Google: CID не открыл точную публичную карточку')

    def _share_observed_seed(self,seed,actual_seed):
        """One own public Share click; only the actual full-FID URL is evidence."""
        from contextlib import nullcontext
        page=self.search_page
        def guard():
            if self.should_stop():raise m.p.Unavailable('Google: навигация прервана')
            if self.source_blocked:raise m.p.Blocked('Google HTTP 403/429')
            current=urlparse(page.url)
            if '/sorry/' in current.path or current.hostname=='consent.google.com':
                raise m.p.Blocked('Google: ограничение или согласие; поиск остановлен')
            if (current.scheme!='https' or current.hostname not in ('www.google.com','maps.google.com')
                or current.username is not None or current.password is not None
                or current.port not in (None,443) or not current.path.startswith('/maps/')):
                raise m.p.Unavailable('Google: URL вне публичных Карт')
            body=page.locator('body').inner_text(timeout=2000)
            if re.search(r'unusual traffic|captcha|не робот',body,re.I):
                raise m.p.Blocked('Google CAPTCHA; поиск остановлен')
            if re.search(r'accounts\.google\.|ServiceLogin|войдите в аккаунт|sign in to continue',body,re.I):
                raise m.p.Unavailable('Google: вход требуется; выдача не подтверждена')
        guard()
        main=page.locator('[role="main"]').filter(has=page.locator('h1'))
        if main.count()!=1:return None
        heading=main.locator('h1')
        if heading.count()!=1 or not heading.is_visible() or m.p.norm(heading.inner_text(timeout=1000))!=m.p.norm(seed.get('name','')):
            return None
        # An already observed different full FID must never be repaired by name.
        if parse_search('<a href="'+page.url.replace('"','&quot;')+'"></a>'):return None
        button=main.locator('button[aria-label="Поделиться"], button[aria-label="Share"]')
        if button.count()!=1 or not button.is_visible() or not button.is_enabled():return None
        if page.locator('[role="dialog"]').count():return None
        def observe(response):
            if response.status in (403,429) and urlparse(response.url).hostname in ('www.google.com','maps.google.com'):
                self.source_blocked=True
        gate=(_GOOGLE_PUBLIC_GATE.slot(time.monotonic()+65,m.p.Unavailable,m.p.Blocked)
              if self.enable_public_batch else nullcontext())
        with gate:
            page.on('response',observe)
            try:
                delay=max(0,0.7-(time.monotonic()-self.last))
                if delay:page.wait_for_timeout(int(delay*1000)+1)
                guard()
                button.click(timeout=self._wait_budget(2000))
                deadline=time.monotonic()+5
                while True:
                    guard()
                    observed=actual_seed()
                    if observed is not None:return observed
                    if parse_search('<a href="'+page.url.replace('"','&quot;')+'"></a>'):return None
                    if time.monotonic()>=deadline:return None
                    page.wait_for_timeout(200)
            except m.p.Blocked as exc:
                self.source_blocked=True
                if self.enable_public_batch:_GOOGLE_PUBLIC_GATE.block(str(exc))
                raise
            finally:
                page.remove_listener('response',observe)
                self.last=time.monotonic()
                # Close only the dialog opened here, never copy/send or Escape.
                dialog=page.locator('[role="dialog"][aria-label="Поделиться"], [role="dialog"][aria-label="Share"]')
                close=dialog.locator('button[aria-label="Закрыть"], button[aria-label="Close"]')
                if not self.source_blocked and not self.should_stop() and dialog.count()==1 and close.count()==1 and close.is_visible():
                    close.click(timeout=1000)

    def get_parsed_row(self,seed):
        """Optional Reader seam: only exact observed link + complete own facts."""
        from urllib.parse import unquote_plus
        self.check_search_prefetch()
        if self.should_stop():return None
        if self.direct_public_first and direct_reference(seed) is not None:
            return self._direct_row(seed)
        if self.enable_public_batch:
            row=self._public_batch_row(seed)
            if row is not None:return row
        fid=seed.get('google_feature_id')
        fact=self._structured.get(fid)
        parsed=parse_search('<a href="'+seed['maps_url'].replace('"','&quot;')+'"></a>')
        if (not fact or self._structured_links.get(fid)!=seed['maps_url'] or not parsed or any(parsed[0][k]!=seed.get(k) for k in
            ('key','google_cid','google_place_id','google_feature_id'))):
            self.structured_diagnostics['misses']+=1
            return None
        name=unquote_plus(urlparse(seed['maps_url']).path.split('/place/',1)[1].split('/')[0])
        metric=seed.get('feed_metrics',{})
        site=m.advertised_site({'site':fact['site']})
        phones=[m.p.phone(p) for p in fact['phones']]
        if (m.p.norm(name)!=m.p.norm(fact['name']) or not site or not all(phones)
            or any(metric.get(k) is not None and metric[k]!=fact[k] for k in ('rating','reviews'))
            or metric.get('rating_status')=='unrated'):
            self.structured_diagnostics['misses']+=1
            return None
        row=dict(seed,source='google',name=fact['name'],address=fact['address'],
            rating=fact['rating'],reviews=fact['reviews'],rating_status='observed',
            site=site,phones=list(dict.fromkeys(phones)),emails=[],telegram=[],whatsapp=[],vk=[],
            categories=fact['categories'][:],notes=[],evidence=[],checked_at=m.p.stamp(),
            branches_min=1,branches_exact=False,branch_scope='city',branches_display='Найдено 1',preparation_status='ready')
        row['evidence']=[dict(url=seed['maps_url'],kind='google_public_search_structured',checked_at=row['checked_at'])]
        row['google_detail_avoided']=True
        self.structured_diagnostics['hits']+=1
        return row

    def collect_search(self,max_scrolls=12):
        """Snapshot each actual feed window; virtualized rows must not be lost.

        A stalled/capped feed is a coverage limit, never city exhaustion.
        No synthetic IDs, category catalog, accounts or protection bypass.
        """
        return '\n'.join(self._feed_batches(self.page,max_scrolls))

    def _feed_batches(self,page,max_scrolls=12,deadline=None):
        seen=set();stale=0;reason='scroll_cap';counts=[]
        feed=page.locator('[role="feed"]')
        for step in count():
            text=page.content()
            if re.search(r'unusual traffic|g-recaptcha|/sorry/|подтвердите,? что вы не робот',text,re.I):
                raise m.p.Blocked('Google: CAPTCHA/ограничение; автоматический обход отключён')
            observed=parse_search(text)
            if self.enable_public_batch:
                # Explicit own labels only, never infer an address from text.
                soup=BeautifulSoup(text,'html.parser')
                for row in observed:
                    fid=row['google_feature_id']
                    if fid not in self._batch_links and len(self._batch_links)<256:
                        self._batch_links[fid]=row['maps_url']
                        anchors=[a for a in soup.select('a[href]') if a.get('href')==row['maps_url']]
                        own={}
                        if len(anchors)!=1:own['ambiguous']=True
                        else:
                            anchor=anchors[0];own['name']=anchor.get('aria-label','').strip()
                            card=anchor.find_parent(attrs={'role':'article'})
                            if card is not None:
                                links=card.select('a[href*="/maps/place/"]');addresses=card.select('[data-item-id="address"]')
                                if len(links)!=1 or len(addresses)>1:own['ambiguous']=True
                                elif addresses:own['address']=re.sub(r'^(?:Адрес|Address):\s*','',addresses[0].get('aria-label','')).strip() or addresses[0].get_text(' ',strip=True)
                        self._batch_own[fid]=own
                if not self.direct_public_first:self._load_public_batch()
            keys={r['key'] for r in observed}
            self._structured_links={r['google_feature_id']:r['maps_url'] for r in observed[:256]}
            from google_maps_structured import page_businesses
            self._remember_structured(page_businesses(text))
            fresh=keys-seen;seen.update(keys);counts.append(len(seen))
            stale=0 if fresh else stale+1
            if self.evidence_dir:
                folder=self.evidence_dir/'search-batches';folder.mkdir(parents=True,exist_ok=True)
                (folder/(str(len(self.search_diagnostics))+'-'+str(step)+'.html')).write_text(text,encoding='utf8')
            # Update before yielding: diagnostics and the complete virtualized DOM
            # window survive a consumer stopping early. No retained HTML tail.
            reason='in_progress'
            if self.should_stop():reason='interrupted'
            elif deadline is not None and time.monotonic()>=deadline:reason='time_budget'
            elif max_scrolls is not None and step>=max_scrolls:reason='scroll_cap'
            elif not feed.count():reason='no_feed'
            elif stale>=3:reason='stalled'
            diagnostic=dict(reason=reason,unique=len(seen),cumulative_counts=list(counts),scrolls=step)
            if step==0:self.search_diagnostics.append(diagnostic)
            else:self.search_diagnostics[-1]=diagnostic
            yield text
            if reason!='in_progress' or self.should_stop():break
            feed.first.evaluate('(el) => { el.scrollTop = el.scrollHeight; }')
            # Local rendering policy, not a documented Google rate limit.
            page.wait_for_timeout(1200)

    def iter_search_batches(self,url):
        """Cooperative feed producer on a dedicated page; never used in threads.

        A checkpoint keeps the active seed. Resume reopens it from the top and
        deduplicates committed IDs; no fragile virtual-scroll cursor is invented.
        """
        try:
            query=self._direct_query(url) if self.direct_public_first else None
            if query:
                facts=self._direct_batch(query)
                if self.should_stop():return
                rows=[]
                for fact in facts.values():
                    cid=fact['derived_cid']
                    seed=dict(key='google:'+cid,google_cid=cid,google_place_id=cid,
                        google_feature_id=fact['fid'],maps_url='https://www.google.com/maps?cid='+cid,
                        maps_url_provenance='DERIVED',name=fact['name'],address=fact['address'])
                    if direct_reference(seed) is not None:rows.append(seed)
                if rows:
                    self.search_diagnostics.append(dict(reason='bounded_public_batch',unique=len(rows),cumulative_counts=[len(rows)],scrolls=0))
                    yield rows
                    return
            self._navigate(url,search=True)
            deadline=(None if self.search_budget_seconds is None else
                      time.monotonic()+self.search_budget_seconds)
            yield from self._feed_batches(self.search_page,max_scrolls=None,deadline=deadline)
        except (m.p.Blocked,m.p.Unavailable):raise
        except Exception as exc:
            raise transport_failure(exc) from exc

    def get(self,url):
        if urlparse(url).hostname not in ('www.google.com','maps.google.com'):
            return self.http.get(url)
        is_search=urlparse(url).path.startswith('/maps/search/')
        try:
            self._navigate(url,search=is_search)
            return '\n'.join(self._feed_batches(self.search_page)) if is_search else self.page.content()
        except (m.p.Blocked,m.p.Unavailable):raise
        except Exception as exc:
            raise transport_failure(exc) from exc

    def _capture_readiness_failure(self,page,requested_url,response,kind):
        """Bounded public-card evidence only; never body/account chrome or scripts.

        Search-envelope FIDs are diagnostic candidates, NOT own-card identity.
        Failure to collect evidence must not replace the original typed failure.
        """
        if not self.evidence_dir:return
        try:
            actual=getattr(page,'url','')
            def public_url(value):
                parsed=urlparse(value)
                if (parsed.scheme!='https' or parsed.hostname not in ('www.google.com','maps.google.com')
                    or parsed.username is not None or parsed.password is not None
                    or parsed.port not in (None,443) or not parsed.path.startswith('/maps/')):return None
                # Keep only public identity parameters; discard account/session query.
                from urllib.parse import parse_qsl,urlencode,urlunparse
                query=urlencode([(k,v) for k,v in parse_qsl(parsed.query) if k in ('cid','hl')])
                return urlunparse((parsed.scheme,parsed.netloc,parsed.path,parsed.params,query,''))[:2048]
            evidence=dict(kind=kind,requested_url=public_url(requested_url),actual_url=public_url(actual),
                          actual_host=urlparse(actual).hostname,http_status=getattr(response,'status',None))
            if evidence['actual_url']:
                evidence['public_dom']=page.evaluate(r'''() => {
                    const visible=e=>e.getBoundingClientRect().height>0;
                    const clean=s=>(s||'').replace(/\s+/g,' ').trim().slice(0,300);
                    return [...document.querySelectorAll('[role="main"]')].filter(visible).slice(0,3).map(main=>({
                        h1:[...main.querySelectorAll('h1')].filter(visible).slice(0,2).map(e=>clean(e.textContent)),
                        label:clean(main.getAttribute('aria-label')),
                        address:[...main.querySelectorAll('[data-item-id="address"]')].filter(visible).slice(0,2).map(e=>clean(e.getAttribute('aria-label')||e.textContent)),
                        place_links:[...main.querySelectorAll('a[href*="/maps/place/"]')].filter(visible).slice(0,12).map(e=>e.href)
                    }));
                }''')
                sources=[]
                for fid in re.findall(r'0x[0-9a-f]+:0x[0-9a-f]+',actual):
                    sources.append(dict(fid=fid,source='actual_url'))
                for main in evidence['public_dom']:
                    links=[]
                    for link in main.pop('place_links',[]):
                        safe=public_url(link)
                        if not safe:continue
                        links.append(safe)
                        for fid in re.findall(r'0x[0-9a-f]+:0x[0-9a-f]+',safe):
                            sources.append(dict(fid=fid,source='visible_main_place_link'))
                    main['place_links']=links
                from google_maps_structured import page_businesses,at
                # This decoder only understands SEARCH envelopes, not a selected
                # single-card payload. Do not promote these FIDs to identity.
                for business in page_businesses(page.content()):
                    fid=at(business,10)
                    if isinstance(fid,str) and re.fullmatch(r'0x[0-9a-f]+:0x[0-9a-f]+',fid):
                        sources.append(dict(fid=fid,source='search_envelope_not_own_card'))
                evidence['full_fid_sources']=sources[:48]
                # Diagnostic candidates only; never used to satisfy identity.
                evidence['selected_card_diagnostic']=page.evaluate(r'''() => {
                    const clean=v=>typeof v==='string'?v.replace(/\s+/g,' ').trim().slice(0,300):null;
                    const attrs=e=>Object.fromEntries(['data-item-id','data-cid','data-fid','data-place-id','data-entity-id','data-feature-id'].map(k=>[k,clean(e.getAttribute(k))]).filter(([,v])=>v));
                    const mains=[...document.querySelectorAll('[role="main"]')].filter(e=>e.getBoundingClientRect().height>0&&e.querySelector('h1')).slice(0,3);
                    const metadata=[...document.querySelectorAll('link[rel="canonical"],meta[property="og:url"]')].slice(0,4).map(e=>{
                        try {const u=new URL(e.getAttribute('href')||e.getAttribute('content')||'',location.href);
                            if(u.protocol!=='https:'||!['www.google.com','maps.google.com'].includes(u.hostname)||!u.pathname.startsWith('/maps/')||u.username||u.password||u.port)return null;
                            return {source:e.tagName==='LINK'?'canonical':'og:url',path:u.pathname.slice(0,2048)};
                        } catch {return null;}
                    }).filter(Boolean);
                    const at=(v,...path)=>path.reduce((a,i)=>Array.isArray(a)?a[i]:undefined,v);
                    // Fixed possible selected-detail envelope, no recursive scan.
                    const raw=at(window.APP_INITIALIZATION_STATE,3,6);
                    let payload=null,status=typeof raw;
                    if(typeof raw==='string'&&raw.length<=4000000){
                        try {payload=JSON.parse(raw.replace(/^\)\]\}'\n/,''));status='decoded';}
                        catch {status='invalid_json';}
                    } else if(typeof raw==='string')status='oversize';
                    const b=at(payload,6),fid=at(b,10),address=at(b,2);
                    return {identity_proven:false,mains:mains.map(main=>({h1:clean(main.querySelector('h1').textContent),attributes:attrs(main),items:[...main.querySelectorAll('[data-item-id]')].slice(0,24).map(attrs)})),metadata,
                        selected_payload:{source:'APP_INITIALIZATION_STATE[3][6] -> [6]',status,envelope_length:Array.isArray(payload)?payload.length:null,business_length:Array.isArray(b)?b.length:null,
                            candidate_full_fid:typeof fid==='string'&&/^0x[0-9a-f]+:0x[0-9a-f]+$/.test(fid)?fid:null,name:clean(at(b,11)),address:Array.isArray(address)?address.slice(0,12).map(clean):null}};
                }''')
            folder=self.evidence_dir/'readiness-failures';folder.mkdir(parents=True,exist_ok=True)
            (folder/(str(time.time_ns())+'.json')).write_text(json.dumps(evidence,ensure_ascii=False),encoding='utf8')
        except Exception:
            pass  # Diagnostic collection must never change source safety/errors.

    def _wait_detail(self,page,url):
        """Bounded own-card readiness; missing review count stays unknown."""
        started=time.monotonic()
        try:return self._wait_detail_fields(page,url)
        finally:self._record_stage('detail_readiness',started)

    def _wait_detail_fields(self,page,url):
        ready_polls=0
        for attempt in range(60):
            self._wait_budget(15000)
            if self.should_stop():raise m.p.Unavailable('Google: ожидание карточки прервано')
            facts=page.evaluate(r'''(expected) => {
                const norm=s => (s||'').replace(/\s+/g,' ').trim().toLowerCase();
                const id=s => (s.match(/!1s(0x[0-9a-f]+:0x[0-9a-f]+)/)||[])[1];
                if (/\/sorry\/|consent\.google\./.test(location.href) || /unusual traffic|g-recaptcha|подтвердите,? что вы не робот/i.test(document.body.innerText)) return {blocked:true};
                const name=decodeURIComponent(new URL(expected).pathname.split('/place/')[1]?.split('/')[0]||'').replace(/\+/g,' ');
                const mains=[...document.querySelectorAll('[role="main"]')].filter(el => {
                    const h=el.querySelector('h1');
                    return h && norm(h.textContent)===norm(el.getAttribute('aria-label')) && norm(h.textContent)===norm(name) && el.getBoundingClientRect().height>0;
                });
                if (!id(expected) || id(location.href)!==id(expected) || mains.length!==1) return {ready:false};
                const main=mains[0], header=main.querySelector('h1').closest('.TIHn2');
                const address=main.querySelector('[data-item-id="address"]');
                const labels=header ? [...header.querySelectorAll('[aria-label]')].map(e=>e.getAttribute('aria-label').trim()) : [];
                const metrics=labels.some(s=>/^([0-9]+|[1-9][0-9]{0,2}(?:[ ,\u00a0\u202f][0-9]{3})+)\s+(отзыв(?:а|ов)?|reviews?)$/i.test(s));
                return {ready:!!address,metrics};
            }''',url)
            if facts.get('blocked'):raise m.p.Blocked('Google CAPTCHA; поиск остановлен')
            if facts.get('ready'):
                ready_polls+=1
                if facts.get('metrics') or ready_polls>=8:return
            else:ready_polls=0
            if attempt<59:page.wait_for_timeout(self._wait_budget(250))
        raise DetailReadinessTimeout('Google: основная карточка не подтверждена за 15 секунд')

    def prefetch_search(self,url):
        """One commit-only navigation, on this worker's existing search page.

        Caller must guarantee it will not resume the overwritten feed. Nothing
        in this transport commits a category turn or accepts a company.
        """
        if self._search_prefetch is not None or self.should_stop():return
        if self.profile_dir is not None and not self.session_verified:return
        try:self._navigate(url,search=True,commit_only=True)
        except m.p.Blocked:
            # Preserve the current company's verdict before propagating the
            # sticky source block. No further Google navigation is permitted.
            self.source_blocked=True
        except m.p.Unavailable:
            # Optional lookahead must not discard the already reviewed current
            # company. Its next category still has the ordinary guarded load.
            # Blocked is deliberately not caught: never retry source challenges.
            self._clear_search_prefetch()

    def check_search_prefetch(self):
        """Pump retained response guards outside website/social error handlers."""
        pending=self._search_prefetch
        if pending is not None:
            page=pending['page']
            page.wait_for_timeout(0)
            if '/sorry/' in page.url or 'consent.google.' in page.url:
                self.source_blocked=True
            try:text=page.content()
            except Exception:
                # A still-changing document is not yet readiness evidence. The
                # exact pending navigation must pass normal guards on consume.
                text=''
            if re.search(r'unusual traffic|g-recaptcha|/sorry/|подтвердите,? что вы не робот',text,re.I):
                self.source_blocked=True
        if self.source_blocked:raise m.p.Blocked('Google: HTTP 403/429 или CAPTCHA; поиск остановлен')

    def _clear_search_prefetch(self):
        pending=self._search_prefetch
        self._search_prefetch=None
        if pending is not None:
            pending['page'].remove_listener('response',pending['observe'])

    def _navigate(self,url,search=False,commit_only=False):
        started=time.monotonic()
        try:
            if not self.enable_public_batch:return self._navigate_guarded(url,search,commit_only)
            with _GOOGLE_PUBLIC_GATE.slot(time.monotonic()+65,m.p.Unavailable,m.p.Blocked):
                try:result=self._navigate_guarded(url,search,commit_only)
                except m.p.Blocked as exc:
                    _GOOGLE_PUBLIC_GATE.block(str(exc));raise
            if search:
                self._batch_rows={};self._batch_links={};self._batch_own={};self._batch_query=None;self._batch_attempted=False
                settings=self.public_batch_settings
                if not commit_only and settings and m.p.norm(settings['city'])=='москва' and settings['include_moscow_region'] is False:
                    from urllib.parse import unquote
                    parsed=urlparse(url)
                    query=unquote(parsed.path[len('/maps/search/'):].rstrip('/')) if parsed.path.startswith('/maps/search/') else ''
                    if query.endswith(' в городе '+settings['city']+' Россия') and 1<=len(query)<=200:self._batch_query=query
            return result
        finally:self._record_stage('search_total' if search else 'detail_total',started)

    def _navigate_guarded(self,url,search=False,commit_only=False):
        if self.source_blocked:raise m.p.Blocked('Google: источник заблокирован; автоматический повтор отключён')
        watched_page=None
        retained=False
        def observe(response):
            if response.status in (403,429) and urlparse(response.url).hostname in ('www.google.com','maps.google.com'):
                self.source_blocked=True
        parsed=urlparse(url)
        if parsed.scheme!='https' or parsed.hostname not in ('www.google.com','maps.google.com') or parsed.username is not None or parsed.password is not None or parsed.port not in (None,443) or not parsed.path.startswith('/maps/'):
            raise m.p.Unavailable('Google: URL вне публичных Карт')
        pending=self._search_prefetch if search else None
        if pending is not None:
            self.check_search_prefetch()
            if pending['url']!=url:
                self._clear_search_prefetch();pending=None
        delay=0 if pending is not None else max(0,0.7-(time.monotonic()-self.last))
        if delay:time.sleep(delay)
        if self.should_stop():raise m.p.Unavailable('Google: навигация прервана')
        try:
            if self.pw is None:
                if self.hide_owned_window:
                    from google_maps_native_windows import WindowsNative
                    self._window_native=WindowsNative()
                    self._window_native.prepare_hidden_collection(self.profile_dir)
                from playwright.sync_api import sync_playwright
                self.pw=sync_playwright().start()
                if self.profile_dir is not None:
                    self.context=self.pw.chromium.launch_persistent_context(str(self.profile_dir),channel='chrome',headless=self.headless,locale='ru-RU',accept_downloads=False,timeout=30000)
                else:
                    self.browser=self.pw.chromium.launch(channel='chrome',headless=self.headless)
                    self.context=self.browser.new_context(locale='ru-RU',accept_downloads=False)
                self._hide_collection_window()
                self.page=self.context.new_page()
                self._hide_collection_window()
            if search and getattr(self,'search_page',None) is None:
                self.search_page=self.context.new_page()
                self._hide_collection_window()
                self.search_page.on('response',self._observe_structured)
            self._hide_collection_window()
            page=self.search_page if search else self.page
            if pending is not None:
                # Keep the original response watcher alive through readiness;
                # never issue a second goto for the same in-flight search.
                observe=pending['observe'];response=pending['response']
                watched_page=page;self._search_prefetch=None
                remaining=max(1,int((pending['load_deadline']-time.monotonic())*1000))
                page.wait_for_load_state('domcontentloaded',timeout=remaining)
            else:
                page.on('response',observe);watched_page=page
            for attempt in range(0 if pending is not None else 2):
                try:
                    navigation_started=time.monotonic()
                    try:
                        response=page.goto(url,wait_until='commit' if commit_only else 'domcontentloaded',timeout=self._wait_budget(30000))
                    finally:self._record_stage('search_navigation' if search else 'detail_navigation',navigation_started)
                    break
                except Exception as exc:
                    if self.source_blocked:raise m.p.Blocked('Google HTTP 403/429') from exc
                    failure=transport_failure(exc)
                    if self.speculation_deadline is not None and (isinstance(failure,TransientUnavailable) or isinstance(exc,SpeculationTimeout)):
                        body=page.evaluate("document.body ? document.body.innerText : ''")
                        if '/sorry/' in page.url or 'consent.google.' in page.url or re.search(r'unusual traffic|captcha|не робот',body,re.I):
                            raise m.p.Blocked('Google CAPTCHA; поиск остановлен') from exc
                        raise SpeculationTimeout('Google: дополнительная навигация отложена') from exc
                    if not isinstance(failure,TransientUnavailable) or attempt or self.should_stop():raise failure from exc
                    # Never retry a timed-out navigation which already displays a challenge.
                    body=page.locator('body').inner_text(timeout=2000)
                    if '/sorry/' in page.url or 'consent.google.' in page.url or re.search(r'unusual traffic|captcha|не робот',body,re.I):
                        raise m.p.Blocked('Google CAPTCHA; поиск остановлен') from exc
                    page.wait_for_timeout(700)  # one paced retry of an idempotent GET only
            if self.source_blocked:raise m.p.Blocked('Google HTTP 403/429')
            if response and response.status in (403,429):raise m.p.Blocked('Google HTTP '+str(response.status))
            if '/sorry/' in page.url or 'consent.google.' in page.url:raise m.p.Blocked('Google: CAPTCHA или согласие требует ручного действия')
            if commit_only:
                self._search_prefetch=dict(url=url,page=page,response=response,observe=observe,
                                           load_deadline=navigation_started+30)
                retained=True
                return
            if self.profile_dir is not None and not self.session_verified:
                from google_maps_auth import LoginBrowser
                # Borrow only the owned page; never launch or close another profile.
                verifier=LoginBrowser.__new__(LoginBrowser);verifier.page=page
                connected=verifier.signed_in()
                self.session_health_callback(connected)
                if not connected:raise m.p.Unavailable('Google: сохранённый вход не подтверждён; повторите вход')
                self.session_verified=True
            selector='[role="feed"] a[href*="/maps/place/"], a[href*="/maps/place/"]' if search else 'h1'
            current=urlparse(page.url)
            soft=(search and self.soft_search_readiness and url not in self._soft_deferred
                  and response is not None and 200<=response.status<300
                  and current.scheme=='https' and current.hostname in ('www.google.com','maps.google.com')
                  and current.path.startswith('/maps/'))
            readiness_started=time.monotonic()
            try:page.wait_for_selector(selector,timeout=self._wait_budget(3000 if soft else 15000))
            except Exception as exc:
                body=page.evaluate("document.body ? document.body.innerText : ''") if self.speculation_deadline is not None else page.locator('body').inner_text(timeout=2000)
                if re.search(r'unusual traffic|captcha|не робот',body,re.I):raise m.p.Blocked('Google CAPTCHA; поиск остановлен')
                if self.source_blocked or '/sorry/' in page.url or 'consent.google.' in page.url:
                    raise m.p.Blocked('Google: ограничение или согласие; поиск остановлен')
                if re.search(r'accounts\.google\.|ServiceLogin|войдите в аккаунт|sign in to continue',body,re.I):
                    raise m.p.Unavailable('Google: вход требуется; выдача не подтверждена') from exc
                current=urlparse(page.url)
                if (search and type(exc).__name__=='TimeoutError'
                    and type(exc).__module__.startswith('playwright.')
                    and response is not None and 200<=response.status<300
                    and current.scheme=='https' and current.hostname in ('www.google.com','maps.google.com')
                    and current.path.startswith('/maps/')
                    and not re.search(r'accounts\.google\.|ServiceLogin|войдите в аккаунт|sign in to continue',body,re.I)):
                    if soft:self._soft_deferred.add(url)
                    self._capture_readiness_failure(page,url,response,'search_readiness_timeout')
                    raise SearchReadinessTimeout('Google: публичная выдача не готова; запрос сохранён') from exc
                if self.speculation_deadline is not None and (isinstance(exc,SpeculationTimeout) or
                    type(exc).__name__=='TimeoutError' and type(exc).__module__.startswith('playwright.')):
                    raise SpeculationTimeout('Google: дополнительная карточка отложена') from exc
                raise m.p.Unavailable('Google: публичная выдача не загрузилась за 15 секунд')
            finally:self._record_stage('search_readiness' if search else 'detail_heading',readiness_started)
            if not search:
                try:self._wait_detail(page,url)
                except DetailReadinessTimeout:
                    self._capture_readiness_failure(page,url,response,'detail_readiness_timeout')
                    raise
            if self.source_blocked:raise m.p.Blocked('Google HTTP 403/429')
        except m.p.Blocked:
            self.source_blocked=True
            raise
        except m.p.Unavailable:raise
        except Exception as exc:
            if self.source_blocked:raise m.p.Blocked('Google HTTP 403/429') from exc
            raise transport_failure(exc) from exc
        finally:
            if watched_page is not None and not retained:watched_page.remove_listener('response',observe)
            self.last=time.monotonic()

    def close(self):
        try:
            self._clear_search_prefetch()
            if self.browser:self.browser.close()
            elif self.profile_dir is not None and getattr(self,'context',None):self.context.close()
        finally:
            if self.pw:self.pw.stop()
            self.page=None;self.search_page=None;self.context=None;self.browser=None;self.pw=None
            self._window_owner=None;self._window_native=None


# Administrative geography only, not a business-category catalog.
# Static snapshot verified against the official territory page (2026-11-05).
# Preserve official district spelling, including the reformed ТиНАО districts.
# No runtime geography fetch, category expansion or Moscow-region settlements.
MOSCOW_GEOGRAPHY_SOURCE = 'https://www.mos.ru/authority/territory/'
MOSCOW_DISTRICTS = {
    'Центральный': tuple('Арбат|Басманный|Замоскворечье|Красносельский|Мещанский|Пресненский|Таганский|Тверской|Хамовники|Якиманка'.split('|')),
    'Северный': tuple('Аэропорт|Беговой|Бескудниковский|Войковский|Восточное Дегунино|Головинский|Дмитровский|Западное Дегунино|Коптево|Левобережный|Молжаниновский|Савёловский|Сокол|Тимирязевский|Ховрино|Хорошёвский'.split('|')),
    'Северо-Восточный': tuple('Алексеевский|Алтуфьевский|Бабушкинский|Бибирево|Бутырский|Лианозово|Лосиноостровский|Марфино|Марьина Роща|Останкинский|Отрадное|Ростокино|Свиблово|Северное Медведково|Северный|Южное Медведково|Ярославский'.split('|')),
    'Восточный': tuple('Богородское|Вешняки|Восточное Измайлово|Восточный|Гольяново|Ивановское|Измайлово|Косино-Ухтомский|Метрогородок|Новогиреево|Новокосино|Перово|Преображенское|Северное Измайлово|Соколиная Гора|Сокольники'.split('|')),
    'Юго-Восточный': tuple('Марьино|Выхино-Жулебино|Люблино|Кузьминки|Рязанский|Текстильщики|Лефортово|Печатники|Южнопортовый|Нижегородский|Капотня|Некрасовка'.split('|')),
    'Южный': tuple('Бирюлёво Восточное|Бирюлёво Западное|Братеево|Даниловский|Донской|Зябликово|Москворечье-Сабурово|Нагатино-Садовники|Нагатинский затон|Нагорный|Орехово-Борисово Северное|Орехово-Борисово Южное|Царицыно|Чертаново Северное|Чертаново Центральное|Чертаново Южное'.split('|')),
    'Юго-Западный': tuple('Академический|Гагаринский|Зюзино|Коньково|Котловка|Ломоносовский|Обручевский|Северное Бутово|Тёплый Стан|Черёмушки|Южное Бутово|Ясенево'.split('|')),
    'Западный': tuple('Дорогомилово|Крылатское|Кунцево|Можайский|Ново-Переделкино|Очаково-Матвеевское|Проспект Вернадского|Раменки|Солнцево|Тропарево-Никулино|Филёвский Парк|Фили-Давыдково'.split('|')),
    'Северо-Западный': tuple('Куркино|Митино|Покровское-Стрешнево|Северное Тушино|Строгино|Хорошево-Мневники|Щукино|Южное Тушино'.split('|')),
    'Зеленоградский': tuple('Крюково|Матушкино|Савёлки|Силино|Старое Крюково'.split('|')),
    'Новомосковский': tuple('Внуково|Коммунарка|Филимонковский|Щербинка'.split('|')),
    'Троицкий': tuple('Вороново|Бекасово|Краснопахорский|Троицк'.split('|')),
}
MOSCOW_OKRUGS = (
    'Центральный', 'Северный', 'Северо-Восточный', 'Восточный',
    'Юго-Восточный', 'Южный', 'Юго-Западный', 'Западный',
    'Северо-Западный', 'Зеленоградский', 'Новомосковский', 'Троицкий',
)


def search_urls(settings):
    """Fresh plans: all RU categories city-wide, or literal selected niches.

    The approved broad catalog is finite and not an unrestricted city census.
    Explicit niches retain the historical district expansion and OR ordering.
    """
    if not any(m.effective_queries(settings)):
        from google_business_categories import ru_categories
        return ['https://www.google.com/maps/search/'+quote(
            category.label_en+' в городе '+settings['city']+' Россия', safe='')+'/?hl=ru'
            for category in ru_categories()]
    return _legacy_search_urls(settings)


def _legacy_search_urls(settings):
    """Frozen pre-catalog plan: resume allowlist only for empty-niche jobs."""
    city=settings['city'];queries=m.effective_queries(settings)
    terms=[q or 'компании' for q in queries]
    texts=[term+' в городе '+city+' Россия' for term in terms]
    if m.p.norm(city)=='москва':
        texts.extend(term+' '+okrug+' административный округ '+city+' Россия'
                     for okrug in MOSCOW_OKRUGS for term in terms)
        # Area-major ordering gives every literal OR term a slot before moving
        # to the next district. The finite frontier is checkpointed as URLs.
        texts.extend(term+' район '+district+' '+city+' Россия'
                     for okrug in MOSCOW_OKRUGS for district in MOSCOW_DISTRICTS[okrug]
                     for term in terms)
    if not any(queries):
        texts.extend(term+' в городе '+city+' Россия' for term in ('предприятия','бизнес'))
    return list(dict.fromkeys('https://www.google.com/maps/search/'+quote(text,safe='')+'/?hl=ru'
                              for text in texts))


class _PublicContactHTTP(m.SafeHTTP):
    """Worker-owned HTTP only; redirects cannot enter coordinator Maps URLs."""
    def _hop(self,url,started,maps):
        if urlparse(url).hostname in ('www.google.com','maps.google.com'):
            raise m.p.Unavailable('Контактный URL ведёт на Google Карты')
        return super()._hop(url,started,maps)


def _enrich_candidate(row,s,fetch,social_cache,cancel):
    """Detached row only. No browser, scheduler, counters or checkpoint access."""
    reason=None
    # Keep the existing website extraction and all social-preview depth/filters.
    if row['site']:
        try:
            doc=BeautifulSoup(fetch(row['site']),'html.parser')
            for e in doc.select('script,style,head,template'):e.decompose()
            found=m.p.contacts(str(doc),row['site'])
            for key in ('phones','emails','telegram'):row[key]=sorted(set(row[key]+found[key]))
            for a in doc.select('a[href]'):
                for channel in ('telegram','whatsapp','vk'):
                    link=a.get('href','')
                    if m.valid_public_channel(link,channel):row[channel]=sorted(set(row[channel]+[link]))
            row['evidence'].append(dict(url=row['site'],kind='public_contacts',checked_at=m.p.stamp()))
        except (m.p.Unavailable,m.p.Blocked,OSError,ValueError) as exc:
            row['preparation_status']='partial';row['notes'].append('Контакты сайта не проверены: '+str(exc)[:180])
    if s['contact_filters_version']==2:
        from social_contact_types import enrich_social_contacts, message_contact_failure
        enrich_social_contacts(row,fetch,social_cache,cancelled=cancel,unavailable=(m.p.Blocked,m.p.Unavailable,OSError,ValueError))
        failure=message_contact_failure(row,s)
        reason='message_contacts_filter' if failure=='message_required' else failure
    elif s.get('telegram_channel_required') or s.get('vk_community_required') or s.get('telegram_bot_required'):reason='message_contacts_filter'
    elif s['phone_required'] and not row['phones']:reason='phone_required'
    else:
        required=[row[k] for k in ('telegram','whatsapp','vk','emails') if s[{'emails':'email_required'}.get(k,k+'_required')]]
        if required and not (all(bool(v) for v in required) if s['message_match']=='all' else any(required)):reason='message_contacts_filter'
    return row,reason


def _public_contact_work(row,s,social_cache,cancel,deadline,evidence_dir,stop):
    """One serial contact task; construct its isolated transport on this thread."""
    http=_PublicContactHTTP(evidence_dir=evidence_dir)
    stats={'fetched':0}
    def stopped():
        return stop.is_set() or cancel.is_set() or (deadline is not None and time.monotonic()>=deadline)
    def fetch(url):
        if stopped():
            raise m.p.Unavailable('Сбор контактов прерван')
        text=http.get(url)
        stats['fetched']+=1
        if re.search(r'unusual traffic|g-recaptcha|/sorry/|подтвердите,? что вы не робот',text,re.I):
            # Identical document guard, but a public-site challenge is local.
            raise m.p.Unavailable('Сайт недоступен: CAPTCHA/ограничение')
        return text
    row,reason=_enrich_candidate(row,s,fetch,social_cache,stopped)
    return row,reason,stats['fetched']


class Reader:
    def __init__(self,local_known=None,evidence_dir=None,fetch=None,*,profile_dir=None,session_health_callback=None,headless=True,hide_owned_window=False,enable_public_batch=False):
        if type(enable_public_batch) is not bool:raise ValueError("Invalid public batch opt-in")
        self.enable_public_batch=enable_public_batch
        if type(headless) is not bool:raise ValueError('Google: некорректный режим браузера')
        if type(hide_owned_window) is not bool:raise ValueError('Google: некорректный режим окна')
        if hide_owned_window and (headless or profile_dir is None):raise ValueError('Google: скрытие требует обычный браузер и отдельный профиль')
        self.hide_owned_window=hide_owned_window
        self.headless=headless
        self.session_health_callback=session_health_callback or (lambda connected:None)
        self.profile_dir=Path(profile_dir) if profile_dir is not None else None
        self.local_known=local_known or (lambda:set())
        self.evidence_dir=Path(evidence_dir) if evidence_dir else None
        self.fetch=fetch

    def run(self,settings,progress_callback,cancel,resume=None):
        s=m.validate_settings(settings); started=time.monotonic()
        # Keep the normalized settings/checkpoint fingerprint unchanged. The
        # bounded-job budget remains valid input but is not an overall deadline
        # in explicit until-target mode (finish_target implies until_target).
        deadline=None if s['until_target'] else started+s['budget_seconds']
        # Version-1 checkpoints without a plan marker belong to the frozen
        # historical allowlist. Never inject fresh categories into an old job.
        from google_business_categories import PLAN_ID
        broad=not any(m.effective_queries(s))
        catalog_plan=broad and (resume is None or isinstance(resume,dict) and 'discovery_plan' in resume)
        seeds=search_urls(s) if not broad or catalog_plan else _legacy_search_urls(s)
        legacy_seeds=[] if catalog_plan else ['https://www.google.com/maps/search/'+quote((q or 'организации')+' в городе '+s['city']+' Россия',safe='')+'/?hl=ru' for q in m.effective_queries(s)]
        state=dict(source='google',version=1,settings=s,results=[],seen=[],pending=[],seeds=seeds,reason='process_restart',progress=dict(stage='collecting',fetched=0,candidates=0,accepted=0,rejected=0,target=s['limit'],elapsed_seconds=0),rejection_counts={})
        contact_constraints=any(s.get(k) for k in (
            'phone_required','telegram_required','whatsapp_required','vk_required',
            'email_required','telegram_channel_required','vk_community_required','telegram_bot_required'))
        # Only new jobs adopt two stages; marker-less checkpoints stay legacy.
        if resume is None and not contact_constraints:
            state['contact_preparation_mode']='shortlist-then-public-v1'
        if resume is None and self.enable_public_batch and m.p.norm(s['city'])=='москва' and not s['include_moscow_region']:
            state['acquisition_mode']=DIRECT_ACQUISITION
        if catalog_plan:state['discovery_plan']=PLAN_ID
        rotating=catalog_plan and (resume is None or isinstance(resume,dict) and 'category_scheduler' in resume)
        if rotating and resume is None:
            canonical_index={url:i for i,url in enumerate(seeds)}
            random.SystemRandom().shuffle(seeds)
            # Canonical catalog indices retain the exact original permutation
            # without doubling the 4047 long, percent-encoded URLs in every event.
            state.update(category_scheduler=CATEGORY_SCHEDULER,seed_order=[canonical_index[u] for u in seeds],deferred={},exhausted=[])
        if resume is not None:
            if not isinstance(resume,dict) or resume.get('source')!='google' or not saved_settings_match(resume.get('settings'),s): raise ValueError('Google checkpoint: настройки или источник не совпадают')
            if 'acquisition_mode' in resume and (resume['acquisition_mode']!=DIRECT_ACQUISITION or not self.enable_public_batch or m.p.norm(s['city'])!='москва' or s['include_moscow_region']):
                raise ValueError('Google checkpoint: несовместимый режим получения')
            if 'contact_preparation_mode' in resume and (resume['contact_preparation_mode']!='shortlist-then-public-v1' or contact_constraints):
                raise ValueError('Google checkpoint: несовместимый режим подготовки')
            if resume.get('version')!=1 or not (resume.get('reason') in ('cancelled','process_restart','discovery_cap','collection_budget','deadline','coverage_limit') or (resume.get('reason')=='preparation_incomplete' and resume.get('contact_preparation_mode')=='shortlist-then-public-v1') or (resume.get('reason')=='source_unavailable' and resume.get('source_retryable') is True)):raise ValueError('Google checkpoint: причина не допускает продолжение')
            for field in ('results','seen','pending','seeds'):
                if not isinstance(resume.get(field),list):raise ValueError('Google checkpoint: неверная очередь')
            if not isinstance(resume.get('progress'),dict) or not isinstance(resume.get('rejection_counts'),dict):raise ValueError('Google checkpoint: неверный прогресс')
            if any(type(resume['progress'].get(k)) is not int or resume['progress'][k]<0 for k in ('fetched','candidates','accepted','rejected','target')):raise ValueError('Google checkpoint: неверные счётчики')
            if any(k in resume['progress'] and (type(resume['progress'][k]) is not int or resume['progress'][k]<0) for k in ('discovered','reviewed','feed_rejected','structured_detail_avoided','detail_timeouts')):raise ValueError('Google checkpoint: неверные счётчики обнаружения')
            if resume['progress']['accepted']!=len(resume['results']) or resume['progress']['target']!=s['limit'] or len(resume['results'])>s['limit']:raise ValueError('Google checkpoint: счётчики не совпадают')
            if any(not isinstance(k,str) or not re.fullmatch(r'google:[0-9]+',k) for k in resume['seen']):raise ValueError('Google checkpoint: неверный seen')
            if 'discovery_plan' in resume and (not catalog_plan or resume['discovery_plan']!=PLAN_ID):raise ValueError('Google checkpoint: неизвестный план категорий')
            allowed_seeds=set(seeds+legacy_seeds)
            if any(not isinstance(u,str) or u not in allowed_seeds for u in resume['seeds']):raise ValueError('Google checkpoint: чужие поисковые запросы')
            deferred_rows=[]
            if any(k in resume for k in ('category_scheduler','seed_order','deferred','exhausted')):
                if not rotating or resume.get('category_scheduler')!=CATEGORY_SCHEDULER:
                    raise ValueError('Google checkpoint: неизвестный scheduler')
                order=resume.get('seed_order');deferred=resume.get('deferred');exhausted=resume.get('exhausted')
                if (not isinstance(order,list) or any(type(i) is not int for i in order)
                    or len(order)!=len(seeds) or set(order)!=set(range(len(seeds)))
                    or len(set(resume['seeds']))!=len(resume['seeds'])
                    or not isinstance(deferred,dict) or not isinstance(exhausted,list)
                    or any(not isinstance(u,str) for u in exhausted)
                    or len(set(exhausted))!=len(exhausted)
                    or not set(exhausted)<=set(resume['seeds'])):
                    raise ValueError('Google checkpoint: неверный scheduler frontier')
                if resume['pending'] and not resume['seeds']:
                    raise ValueError('Google checkpoint: очередь без ниши')
                for url,rows in deferred.items():
                    if url not in allowed_seeds or url not in resume['seeds'] or url==next(iter(resume['seeds']),None) or not isinstance(rows,list):
                        raise ValueError('Google checkpoint: чужие запросы deferred')
                    deferred_rows.extend(rows)
            for row in resume['pending']+deferred_rows+resume['results']:
                if not isinstance(row,dict) or not isinstance(row.get('maps_url'),str):raise ValueError('Google checkpoint: неверная карточка')
                parsed=parse_search('<a href="'+row['maps_url'].replace('"','&quot;')+'"></a>')
                if not parsed and resume.get('acquisition_mode')==DIRECT_ACQUISITION:
                    reference=direct_reference(row)
                    parsed=[reference] if reference is not None else []
                if not parsed or parsed[0]['key']!=row.get('key'):raise ValueError('Google checkpoint: чужой идентификатор/URL')
                if rotating and (row.get('source','google')!='google' or any(
                    field in row and row[field]!=parsed[0][field]
                    for field in ('google_cid','google_place_id','google_feature_id'))):
                    raise ValueError('Google checkpoint: чужой источник/идентификатор')
                if row in resume['results'] and (row.get('source')!='google' or not isinstance(row.get('address'),str) or not isinstance(row.get('phones'),list)):raise ValueError('Google checkpoint: неверный результат')
            state=copy.deepcopy(resume)
            state['settings']=s
        state['source_retryable']=False
        results=state['results']; progress=state['progress']; errors=[]; social_cache={}
        two_stage=state.get('contact_preparation_mode')=='shortlist-then-public-v1'
        direct_mode=state.get('acquisition_mode')==DIRECT_ACQUISITION
        from contact_preparation import preparation_remaining, drain_contacts
        collection_prior=progress.get('collection_elapsed_seconds',0)
        preparation_prior=progress.get('preparation_elapsed_seconds',0)
        preparation_started=None
        collection_reason=state.get('collection_reason')
        def preparation_counts():
            pending=sum(preparation_remaining(r)>0 for r in results)
            ready=sum(r.get('preparation_status')=='ready' and not preparation_remaining(r) for r in results)
            return dict(enabled=True,shortlisted=len(results),prepared=len(results)-pending,
                        ready=ready,partial=len(results)-pending-ready,pending=pending,reason=collection_reason)
        def public_summary():
            summary=dict(reason=state['reason'],source_retryable=state['source_retryable'],limitations=limitations,rejection_counts=state['rejection_counts'])
            if two_stage:
                counts=preparation_counts()
                summary.update(collection=counts,preparation_pending=counts['pending'],preparation_resumable=bool(counts['pending']))
            return summary
        progress.setdefault('reviewed',progress['candidates'])
        progress.setdefault('feed_rejected',0)
        progress.setdefault('structured_detail_avoided',0)
        progress.setdefault('detail_timeouts',0)
        def pending_rows():
            return state['pending']+[r for rows in state.get('deferred',{}).values() for r in rows]
        def queued_keys():
            return set(state['seen'])|{r['key'] for r in pending_rows()}|{r['key'] for r in results}
        progress.setdefault('discovered',len(queued_keys()))
        limitations=['Публичная ограниченная выдача Google Maps не является полным списком города.','Количество филиалов — наблюдаемый минимум; точное число сети не проверено.','Автоматический план: 4047 RU-категорий стороннего снимка Google Business Profile от 2026-10-31; исходные английские названия, запросы по всему городу. Это не официальный полный актуальный перечень Google Maps; ранжирование и языковое соответствие ограничивают охват.' if catalog_plan else 'Продолжается прежний сохранённый план без добавления новых категорий.' if broad else 'Выбранные ниши передаются буквально; выдача ранжируется Google и не гарантирует полный охват.','Лента читается порциями, в том числе после 12 прокруток, пока появляются новые карточки и позволяет бюджет времени; отсутствие ленты или новых карточек означает предел доступного охвата, а не отсутствие других компаний.','Прерванная лента при продолжении открывается заново; уже обработанные и сохранённые в очереди идентификаторы не проверяются повторно. Изменения живой выдачи могут менять доступный охват.']
        def publish():
            if transport is not None and hasattr(transport,'stage_timings'):
                progress['google_wait_timings']=copy.deepcopy(transport.stage_timings)
            if transport is not None and hasattr(transport,'structured_diagnostics'):
                progress['structured_search']=dict(transport.structured_diagnostics)
            if transport is not None and hasattr(transport,'public_batch_diagnostics'):
                progress.update(transport.public_batch_diagnostics)
            progress.update(accepted=len(results),elapsed_seconds=round(time.monotonic()-started,2),frontier_size=len(pending_rows())+len(state['seeds']))
            if two_stage:
                now=time.monotonic()
                progress['collection_elapsed_seconds']=round(collection_prior+max(0,(preparation_started or now)-started),3)
                progress['preparation_elapsed_seconds']=round(preparation_prior+(max(0,now-preparation_started) if preparation_started is not None else 0),3)
                counts=preparation_counts()
                progress.update(shortlisted=len(results),prepared=counts['prepared'],
                    preparation_total=len(results),preparation_processed=counts['prepared'])
            progress_callback(copy.deepcopy(dict(progress=progress,results=results,checkpoint=state,summary=public_summary())))
        # Preserve legacy fake/custom constructor signatures when opt-in is off.
        window_options={'hide_owned_window':True} if self.hide_owned_window else {}
        if self.enable_public_batch:window_options['enable_public_batch']=True
        transport=None if self.fetch else (PublicBrowserTransport(self.evidence_dir,profile_dir=self.profile_dir,headless=self.headless,**window_options)
                                          if self.profile_dir is not None else PublicBrowserTransport(self.evidence_dir,**({'enable_public_batch':True} if self.enable_public_batch else {})))
        if transport:
            if self.enable_public_batch:transport.public_batch_settings=s
            transport.direct_public_first=direct_mode
            transport.session_health_callback=self.session_health_callback
            transport.should_stop=lambda:cancel.is_set() or (deadline is not None and time.monotonic()>=deadline)
            if s['until_target']:transport.search_budget_seconds=None
            transport.soft_search_readiness=rotating and len(state['seeds'])>1
        page_fetch=self.fetch or transport.get
        def fetch(url):
            try:text=page_fetch(url)
            except (TimeoutError,ConnectionError) as exc:raise transport_failure(exc) from exc
            progress['fetched']+=1
            if self.evidence_dir:
                self.evidence_dir.mkdir(parents=True,exist_ok=True)
                key=hashlib.sha256(url.encode()).hexdigest()[:20]
                (self.evidence_dir/(key+'.html')).write_text(text,encoding='utf8')
                metadata=dict(url=url,source='google',checked_at=m.p.stamp())
                if transport and urlparse(url).path.startswith('/maps/search/'):
                    metadata['discovery']=copy.deepcopy(transport.search_diagnostics[-1:])
                (self.evidence_dir/(key+'.json')).write_text(json.dumps(metadata,ensure_ascii=False),encoding='utf8')
            if re.search(r'unusual traffic|g-recaptcha|/sorry/|подтвердите,? что вы не робот',text,re.I):raise m.p.Blocked('Google: CAPTCHA/ограничение; автоматический обход отключён')
            return text
        def detail_row(seed,force_detail=False):
            if transport and self.enable_public_batch and transport.speculation_deadline is None:
                from urllib.parse import unquote
                current=urlparse(state['seeds'][0]) if state['seeds'] else None
                transport.public_batch_queue_query=(unquote(current.path[len('/maps/search/'):].rstrip('/'))
                    if current and current.path.startswith('/maps/search/') else None)
            getter=getattr(transport,'get_parsed_row',None)
            row=getter(seed) if callable(getter) and not force_detail else None
            if row is not None:
                if (direct_mode and contact_constraints and row.get('google_maps_detail_pending')
                    and metric_rejection(row,s,known_only=True) is None):
                    return detail_row(row,force_detail=True)
                progress['structured_detail_avoided']+=1
                return row
            observed=seed
            if direct_mode and direct_reference(seed) is not None:
                query=seed.get('google_public_query') or transport.public_batch_queue_query
                observed=transport.observed_detail_seed(seed,query)
            row=parse_detail(fetch(observed['maps_url']),seed)
            if observed is not seed:
                row['evidence']=[dict(url=observed['maps_url'],kind='google_public_detail',checked_at=row['checked_at'])]
                # The same observed full FID may omit the standalone country
                # component. Preserve all street/house/postcode tokens and the
                # original addresses; do not generalize to fuzzy matching.
                def address_identity(value):
                    return m.p.norm(','.join(part for part in value.split(',') if part.strip().casefold()!='россия'))
                if seed.get('name') and (m.p.norm(seed['name'])!=m.p.norm(row['name']) or address_identity(seed['address'])!=address_identity(row['address'])):
                    raise DetailFactsConflict(seed,row)
                row['google_maps_detail_pending']=False
            row.pop('google_detail_avoided',None)
            return row
        status='partial';state['reason']='process_restart';progress['stage']='preparing' if two_stage and len(results)>=s['limit'] else 'collecting';progress['source']='google';publish()
        try:
            known=self.local_known()
            if not isinstance(known,set):raise ValueError('Локальный дедуп не подтверждён')
        except Exception as exc:
            state['reason']='local_dedup_unavailable';progress['stage']='finished';publish()
            return copy.deepcopy(dict(status='failed',results=results,progress=progress,checkpoint=state,errors=[dict(error=str(exc)[:400])],summary=dict(reason=state['reason'],source_retryable=state['source_retryable'],accepted=len(results),requested=s['limit'],shortfall=s['limit']-len(results),limitations=limitations,rejection_counts=state['rejection_counts'])))
        search_batches=None; consumer_steps=0; discovery_limited=False
        consecutive_search_timeouts=0
        consecutive_detail_timeouts=0
        deferred_detail_keys=set()  # at most one ordinary attempt per row/window
        # One contact I/O task plus one coordinator-owned detail reservation.
        # The lookahead never leaves pending/deferred until its ordered turn.
        # Keep it across accepted-category rotation, without growing a cache.
        contact_executor=None
        contact_stop=Event()
        detail_lookahead=None
        lookahead_error=None
        def finish_lookahead():
            nonlocal lookahead_error
            if transport:transport.check_search_prefetch()
            if lookahead_error is not None:
                exc=lookahead_error;lookahead_error=None
                raise exc
        def advance_category():
            """Commit the next turn before callbacks/cancellation; no scroll cursor.

            Deferred rows own their finite seed even after its feed is exhausted.
            Only an empty exhausted seed leaves the ring, permanently.
            """
            nonlocal search_batches,consumer_steps
            if search_batches is not None:
                close=getattr(search_batches,'close',None)
                if close:close()
                search_batches=None
            current=state['seeds'].pop(0)
            if state['pending'] or current not in state['exhausted']:
                if state['pending']:state['deferred'][current]=state['pending']
                state['seeds'].append(current)
            else:state['exhausted'].remove(current)
            state['pending']=state['deferred'].pop(state['seeds'][0],[]) if state['seeds'] else []
            consumer_steps=0
        try:
            while len(results)<s['limit'] and (state['pending'] or state['seeds']):
                if cancel.is_set():status='cancelled';state['reason']='cancelled';break
                if deadline is not None and time.monotonic()>=deadline:state['reason']='deadline';break
                if rotating and state['seeds'][0] in state['exhausted'] and not state['pending']:
                    advance_category();publish();continue
                if discovery_limited and (rotating or not state['pending']):
                    state['reason']='collection_budget';break
                # One synchronous coordinator; at most two browser pages, no
                # cross-thread Playwright objects. Backpressure retains the entire
                # committed batch (including overflow) in the durable pending tail.
                # Reserve up to three steps for detail, website, and one
                # speculative detail: yield after >=2 prior steps, at most four
                # per consumer slice. Cached detail consumption is conservative.
                # Committed batches (including overflow) stay durable. Queue size
                # must not starve discovery: after each bounded consumer slice,
                # resume the feed even with >128 pending cards. A completed feed
                # hands its discovery slot directly to the next geographic seed.
                if transport and not discovery_limited and state['seeds'] and (not rotating or state['seeds'][0] not in state['exhausted']) and (not state['pending'] or consumer_steps>=2):
                    transport.soft_search_readiness=rotating and len(state['seeds'])>1
                    if search_batches is None:
                        search_batches=iter(transport.iter_search_batches(state['seeds'][0]))
                        progress['fetched']+=1
                    try:
                        batch=next(search_batches)
                        rows=batch if direct_mode and isinstance(batch,list) else parse_search(batch)
                        consecutive_search_timeouts=0
                    except SearchReadinessTimeout:
                        consecutive_search_timeouts+=1
                        progress['search_timeouts']=progress.get('search_timeouts',0)+1
                        # Keep this seed and every deferred row for a later turn.
                        # Never classify an unready document as an exhausted feed.
                        # Three consecutive failures stop source-wide probing.
                        if not rotating or len(state['seeds'])<2 or consecutive_search_timeouts>=3:raise
                        if not any(x.startswith('Отдельная выдача Google') for x in limitations):
                            limitations.append('Отдельная выдача Google не загрузилась вовремя; ниша сохранена в очереди, поиск продолжен по другим нишам.')
                        advance_category();publish();continue
                    except StopIteration:
                        search_batches=None;consumer_steps=3
                        if transport.search_diagnostics and transport.search_diagnostics[-1]['reason'] in ('time_budget','scroll_cap'):
                            discovery_limited=True
                        elif rotating:
                            state['exhausted'].append(state['seeds'][0])
                            # A completed producer hands discovery to the next
                            # seed promptly, retaining its unreviewed rows.
                            if len(state['seeds'])>1:advance_category()
                        else:state['seeds'].pop(0)
                        publish();continue
                    queued=queued_keys()
                    fresh=[r for r in rows if r['key'] not in queued]
                    progress['discovered']+=len(fresh);state['pending'].extend(fresh)
                    consumer_steps=0;publish();continue
                if state['pending']:
                    consumer_steps+=1
                    seed=state['pending'][0]
                    if seed['key'] in state['seen']:
                        state['pending'].pop(0);continue
                    if seed['key'] in known:
                        consecutive_detail_timeouts=0
                        state['seen'].append(seed['key']);state['pending'].pop(0)
                        progress['reviewed']+=1;progress['rejected']+=1
                        state['rejection_counts']['already_known']=state['rejection_counts'].get('already_known',0)+1
                        publish();continue
                    reason=feed_rejection(seed,s)
                    if reason:
                        consecutive_detail_timeouts=0
                        state['seen'].append(seed['key']);state['pending'].pop(0)
                        progress['reviewed']+=1;progress['rejected']+=1;progress['feed_rejected']+=1
                        state['rejection_counts'][reason]=state['rejection_counts'].get(reason,0)+1
                        publish();continue
                    if detail_lookahead is not None and detail_lookahead['key']==seed['key']:
                        row=detail_lookahead;detail_lookahead=None
                    else:
                        if seed['key'] in deferred_detail_keys:
                            raise DetailReadinessTimeout('Google: отложенная карточка сохранена; повторите продолжение')
                        try:
                            row=detail_row(seed)
                        except (SearchReadinessTimeout,DetailReadinessTimeout):
                            # Exact-card resolution can time out while searching
                            # by name/CID before ordinary detail readiness starts.
                            # It owns this same untouched pending card, not the
                            # discovery feed or a source-wide protection failure.
                            consecutive_detail_timeouts+=1
                            progress['detail_timeouts']+=1
                            if not any(x.startswith('Отдельная карточка Google') for x in limitations):
                                limitations.append('Отдельная карточка Google не готова: вся очередь ниши сохранена без проверки и отсева. При нескольких нишах поиск продолжается по другим; при одной нише, трёх последовательных таймаутах или повторном круге приостанавливается для продолжения.')
                            # Never consume/mark seen or award an accepted turn.
                            # Reuse the existing FIFO/deferred checkpoint contract.
                            finish_lookahead()
                            if not rotating or len(state['seeds'])<2 or consecutive_detail_timeouts>=3:raise
                            deferred_detail_keys.add(seed['key'])
                            advance_category();publish();continue
                    consecutive_detail_timeouts=0
                    state['seen'].append(row['key']);state['pending'].pop(0);progress['candidates']+=int(not row.get('google_detail_avoided',False));progress['reviewed']+=1
                    reason=None
                    if not m.is_in_scope(row['address'],s['city'],s['include_moscow_region']):reason='outside_city'
                    elif category_conflict(row,s):reason='category_conflict'
                    elif s['hide_networks'] or s['branches_enabled'] and (s['branches_min']>1 or s['branches_max'] is not None):reason='branch_count_unverified'
                    else:reason=metric_rejection(row,s)
                    if reason is None and (set(m.p.identity(row))-{k for k in m.p.identity(row) if k.startswith('name:')}) & known:reason='already_known'
                    if reason is None and s['site_enabled'] and (s['site_mode']=='without' and row['site'] or s['site_mode']=='with' and not row['site']):reason='site_filter'
                    if reason is None and two_stage:
                        # Business/site qualification is complete, NOT contacts.
                        row['preparation_status']='pending'
                    if reason is None and not two_stage:
                        # Replace commit-only next-search navigation with bounded
                        # detail overlap. Never overwrite a suspended feed or move
                        # the scheduler before the current contact verdict.
                        contact_constraints=any(s.get(k) for k in (
                            'phone_required','telegram_required','whatsapp_required',
                            'vk_required','email_required','telegram_channel_required',
                            'vk_community_required','telegram_bot_required'))
                        if transport:
                            if contact_executor is None:
                                contact_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='google-public-contacts')
                            future=contact_executor.submit(_public_contact_work,
                                copy.deepcopy(row),s,social_cache,cancel,deadline,
                                self.evidence_dir,contact_stop)
                            if row['site']:consumer_steps+=1
                            speculation_started=None
                            try:
                                # Only one observed FIFO card may be reserved.
                                # Its seed remains checkpointed, including when
                                # it becomes deferred on accepted-only rotation.
                                if (not direct_mode and not future.done() and detail_lookahead is None
                                    and transport.pw is not None
                                    and (transport.profile_dir is None or transport.session_verified)
                                    and not cancel.is_set()
                                    and (deadline is None or time.monotonic()<deadline)
                                    and (len(results)+1<s['limit'] or contact_constraints)):
                                    speculation_started=time.monotonic()
                                    # One shared budget covers next-search, detail
                                    # navigation and unchanged field readiness.
                                    transport.speculation_deadline=speculation_started+2.0
                                    next_rows=state['pending']
                                    if rotating and not contact_constraints and len(state['seeds'])>1:
                                        next_url=state['seeds'][1]
                                        next_rows=state['deferred'].get(next_url,[])
                                        if not next_rows and next_url not in state['exhausted']:
                                            # Acquire the actual next niche, not a card
                                            # deferred for an entire 4047-category ring.
                                            # Contact qualification cannot reject this
                                            # current row, so its old feed won't resume.
                                            batch=iter(transport.iter_search_batches(next_url))
                                            progress['fetched']+=1
                                            try:
                                                observed=parse_search(next(batch))
                                            except StopIteration:
                                                observed=[]
                                            finally:batch.close()
                                            queued=queued_keys()
                                            next_rows=[r for r in observed if r['key'] not in queued]
                                            progress['discovered']+=len(next_rows)
                                            if next_rows:state['deferred'][next_url]=next_rows
                                    if not future.done() and next_rows:
                                        next_seed=next_rows[0]
                                        if (next_seed['key'] not in state['seen']
                                            and next_seed['key'] not in known
                                            and feed_rejection(next_seed,s) is None):
                                            detail_lookahead=detail_row(next_seed)
                                            consumer_steps+=1
                            except (SearchReadinessTimeout,DetailReadinessTimeout,SpeculationTimeout):
                                # Optional next-niche acquisition must not turn
                                # the ordinary retryable rotation into a fatal stop.
                                # Its untouched seed will pass normal handling.
                                progress['lookahead_timeouts']=progress.get('lookahead_timeouts',0)+1
                            except Exception as exc:
                                # Drain current contacts, durably commit its
                                # verdict, then surface the real source failure.
                                # The speculative seed has not been consumed.
                                lookahead_error=exc
                                if isinstance(exc,m.p.Blocked):contact_stop.set()
                            finally:
                                transport.speculation_deadline=None
                                if speculation_started is not None:transport._record_stage('speculation',speculation_started)
                                row,reason,contact_fetched=future.result()
                                progress['fetched']+=contact_fetched
                        else:
                            # Injected fetch adapters keep their original owning
                            # thread and semantics; they are not assumed safe.
                            if row['site']:consumer_steps+=1
                            row,reason=_enrich_candidate(row,s,fetch,social_cache,cancel)
                    if reason:
                        progress['rejected']+=1;state['rejection_counts'][reason]=state['rejection_counts'].get(reason,0)+1;publish()
                        finish_lookahead()
                        continue
                    results.append(row)
                    if rotating:advance_category()
                    publish()
                    # The current verdict is durable before a speculative next
                    # detail can stop the source; never lose a reviewed company.
                    finish_lookahead()
                    if len(results)>=s['limit']:
                        status='partial' if two_stage else 'completed'
                        state['reason']='process_restart' if two_stage else 'limit_reached'
                        break
                else:
                    url=state['seeds'][0];rows=parse_search(fetch(url))
                    if rotating:state['exhausted'].append(url)
                    else:state['seeds'].pop(0)
                    queued=queued_keys()
                    fresh=[r for r in rows if r['key'] not in queued]
                    progress['discovered']+=len(fresh);state['pending'].extend(fresh);publish()
            else:state['reason']='limit_reached' if len(results)>=s['limit'] else 'coverage_limit'
            if two_stage and status!='cancelled' and results:
                collection_reason='limit_reached' if len(results)>=s['limit'] else state['reason']
                state['collection_reason']=collection_reason
                # Never persist completed at shortlist 100%. One same-job,
                # resumable queue owns the rows and their additive facts.
                status='partial';state['reason']='process_restart'
                preparation_started=time.monotonic()
                progress['stage']='preparing'
                progress.setdefault('preparation_started_at',m.p.stamp())
                publish()
                public_http=None if self.fetch else _PublicContactHTTP(evidence_dir=self.evidence_dir)
                def preparation_check():
                    # Collection deadline is NOT the preparation slice budget.
                    if cancel.is_set():raise m.p.Stopped('cancelled')
                def preparation_fetch(url):
                    preparation_check()
                    text=(self.fetch if self.fetch else public_http.get)(url)
                    progress['fetched']+=1
                    return text
                for row in results:
                    preparation_check()
                    if not preparation_remaining(row):continue
                    if row.get('google_maps_detail_pending'):
                        # Browser detail is deferred, never silently skipped.
                        # Preserve accepted identity and pending state on failure.
                        saved_should_stop=transport.should_stop
                        transport.should_stop=lambda:cancel.is_set()
                        try:
                            detail=detail_row(row,force_detail=True)
                        except (SearchReadinessTimeout,DetailReadinessTimeout,DetailFactsConflict) as exc:
                            # One ordinary attempt per row/run; retain the exact
                            # pending row and prepare independent rows instead.
                            preparation_check()
                            state['source_retryable']=True
                            diagnostic=dict(error=str(exc)[:400],key=row['key'])
                            if isinstance(exc,DetailFactsConflict):
                                diagnostic.update(phase='detail_facts_conflict',conflicts=exc.conflicts)
                            errors.append(diagnostic)
                            publish()
                            continue
                        finally:transport.should_stop=saved_should_stop
                        for key in ('site','phones','emails','telegram','whatsapp','vk'):
                            if key=='site':row[key]=detail[key]
                            else:row[key]=sorted(set(row.get(key,[])+detail.get(key,[])))
                        row['evidence'].extend(detail['evidence'])
                        row['google_maps_detail_pending']=False
                        publish()
                    drain_contacts(row,fetch=preparation_fetch,check=preparation_check,persist=publish)
                    row['preparation_status']='ready' if row['contact_preparation']['complete'] else 'partial'
                    row['preparation_outcome']='completed' if row['contact_preparation']['complete'] else 'unavailable'
                    publish()
                if any(preparation_remaining(row)>0 for row in results):
                    state['reason']='preparation_incomplete'
                else:
                    state['reason']=collection_reason
                    status='completed' if len(results)>=s['limit'] else 'partial'
        except m.p.Stopped:
            status='cancelled';state['reason']='cancelled'
        except m.p.Blocked as exc:
            status='blocked';state['reason']='source_blocked';errors.append(dict(error=str(exc)[:400]))
        except m.p.Unavailable as exc:
            if cancel.is_set():
                state['reason']='cancelled';status='cancelled'
            elif deadline is not None and time.monotonic()>=deadline:
                state['reason']='deadline';status='partial'
            else:
                state['source_retryable']=isinstance(exc,TransientUnavailable)
                state['reason']='source_unavailable';status='partial' if results else 'failed';errors.append(dict(error=str(exc)[:400]))
        finally:
            contact_stop.set()
            if contact_executor is not None:contact_executor.shutdown(wait=True,cancel_futures=True)
            if transport:transport.close()
        progress['stage']='finished';publish()
        return copy.deepcopy(dict(status=status,results=results,progress=progress,checkpoint=state,errors=errors,summary=public_summary()|dict(accepted=len(results),requested=s['limit'],shortfall=max(0,s['limit']-len(results)))))
