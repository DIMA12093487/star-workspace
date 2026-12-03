"""Read-only lead discovery. No Sheets writes or customer messaging.
All external requests are bounded; absent evidence is not an empty result.
"""
import argparse
import datetime as dt
import hashlib
import html
import ipaddress
import json
import math
import re
import socket
import subprocess
import sys
import os
import time
from pathlib import Path
from urllib.parse import quote, urlparse, urljoin

class Unavailable(RuntimeError): pass
class Blocked(Unavailable): pass
class Stopped(RuntimeError): pass
class BudgetExpired(Stopped): pass

def stamp(): return dt.datetime.now(dt.timezone.utc).isoformat()

def objects(text):
    decoder=json.JSONDecoder()
    for m in re.finditer(r'\{(?=\s*"(?:type|id|name|title|geoid|kind|businessId)")', text):
        try:
            item,_=decoder.raw_decode(text[m.start():])
            if isinstance(item,dict): yield item
        except (ValueError,RecursionError): continue

def assert_page(text):
    if re.search(r'showcaptcha|smartcaptcha|captcha-container|подтвердите, что вы не робот|access denied',text,re.I):
        raise Blocked('Публичная страница заблокирована/капча (включая HTTP 200)')

def parse_businesses(text):
    assert_page(text)
    found={}; saw_business=False
    for d in objects(text):
        if 'fullAddress' not in d or 'ratingData' not in d: continue
        saw_business=True
        if any(d.get(k) for k in ('isAdvertisement','isAdvert','advertisement','isPromoted','isAd','advert')): continue
        oid=str(d.get('id') or d.get('businessId') or '')
        if not oid.isdigit(): continue
        rd=d.get('ratingData') or {}; rating=rd.get('ratingValue'); reviews=rd.get('reviewCount')
        if type(rating) not in (int,float) or not math.isfinite(rating) or not 0<=rating<=5: rating=None
        if type(reviews) is not int or reviews<0: reviews=None
        found[oid]={'id':oid,'name':d.get('shortTitle') or d.get('title') or d.get('name') or '',
            'address':d['fullAddress'],'rating':rating,'reviews':reviews,'chain':d.get('chain') or {},
            'phones':d.get('phones') or [],'urls':d.get('urls') or [],'site':d.get('url'),
            'status':d.get('status'),'seoname':d.get('seoname') or '', 'categories':d.get('categories') or []}
    if not found:
        if saw_business: return []
        # Empty is supported only when structured backend explicitly reports zero.
        if re.search(r'"(?:total|totalResults)"\s*:\s*0',text): return []
        raise Unavailable('Нет проверяемых SSR business объектов; пустая оболочка не равна пустой выдаче')
    return list(found.values())

DEFAULTS={'version':1,'limit':20,'city':'Москва','rating_min':0,'rating_max':4.2,'branches_min':4,'branches_max':None,'branch_scope':'city','categories':[],'reviews_min':0,'reviews_max':None,'include_unrated':True,'contact_required':'any','exclude_keywords':[],'exclude_known':True,'one_per_chain':True,'active_only':True,'review_check':True,'budget_minutes':20}
MIXED=['мебель','салоны красоты','стоматология','ветклиника','автосервис','кофейня','фитнес','барбершоп','химчистка','цветы','окна двери']
def defaults(): return json.loads(json.dumps(DEFAULTS))

class Pipeline:
    """Inject network boundaries for offline tests. Checkpoint is JSON-safe.
    No cross-run HTTP cache: evidence expires on process restart.
    """
    def __init__(self,settings,fetch=None,sheets=None,known=None,emit=None,control=None,checkpoint=None,evidence_dir=None):
        self.s=settings.copy(); self.fetch=fetch or PublicHTTP(evidence_dir=evidence_dir).get
        self.sheets=sheets or read_sheets; self.known=set(known or [])
        self.emit=emit or (lambda result: True); self.control=control or (lambda cp,pr: None)
        self.cp=json.loads(json.dumps(checkpoint)) if checkpoint else {'version':1,'query_index':0,'queue':[],'accepted_keys':[], 'seen':[], 'fetched':0,'candidates':0,'rejected':0,'accepted':0,'reason_counts':{},'limitations':[],'work_seconds':0}
        self.cache={}; self.failures={}; self.stage='initializing'
    def progress(self):
        return {k:self.cp[k] for k in ('fetched','candidates','rejected','accepted','reason_counts')}|{'stage':self.stage}
    def check(self):
        self.control(self.cp,self.progress())
        if self.cp['work_seconds']>=self.s['budget_minutes']*60: raise BudgetExpired('work_budget')
    def operation(self,fn):
        self.check(); start=time.monotonic()
        try: return fn()
        finally:
            self.cp['work_seconds']+=time.monotonic()-start
            self.check()
    def page(self,url):
        if url in self.failures: raise self.failures[url]
        if url not in self.cache:
            self.cp['fetched']+=1
            try: self.cache[url]=self.operation(lambda:self.fetch(url))
            except Unavailable as exc:
                self.failures[url]=exc
                raise
        return self.cache[url]
    def reject(self,reason):
        self.cp['rejected']+=1
        counts=self.cp['reason_counts']; counts[reason]=counts.get(reason,0)+1
    def limitation(self,message):
        if message not in self.cp['limitations']: self.cp['limitations'].append(str(message)[:400])
        self.cp['limitations']=self.cp['limitations'][-30:]
    def city_root(self):
        city=self.s['city']
        supported={'Москва':'https://yandex.ru/maps/213/moscow/','Санкт-Петербург':'https://yandex.ru/maps/2/saint-petersburg/'}
        if city in supported: return supported[city]
        page=self.page('https://yandex.ru/maps/?text='+quote(city))
        ids=set()
        for d in objects(page):
            if d.get('kind')=='locality' and norm(d.get('name',''))==norm(city) and str(d.get('geoid','')).isdigit(): ids.add(str(d['geoid']))
        if len(ids)!=1: raise Unavailable('География города не подтверждена однозначно: '+city+'; укажите регион/полное название')
        return 'https://yandex.ru/maps/'+ids.pop()+'/'
    def flush_pending(self):
        result=self.cp.get('pending_result')
        if result:
            self.check()
            accepted=self.emit(result)
            if accepted and result['key'] not in self.cp['accepted_keys']:
                self.cp['accepted_keys'].append(result['key']); self.cp['accepted']+=1
            elif not accepted: self.reject('controller_known_or_limit')
            if self.s['one_per_chain']: self.known.update(identity(result))
            else: self.known.add(result['key'])
            self.cp['pending_result']=None
            if self.cp['queue']: self.cp['queue'].pop(0)
            self.check()
    def run(self):
        self.check()
        if self.s['exclude_known']:
            self.stage='sheets_dedup'; self.known.update(self.operation(self.sheets))
        self.stage='geography'; root=self.city_root()
        queries=self.s['categories'] or MIXED
        self.flush_pending()
        while self.cp['accepted']<self.s['limit']:
            self.check()
            if not self.cp['queue']:
                i=self.cp['query_index']
                if i>=len(queries): break
                self.stage='discovery'; url=root+'search/'+quote(queries[i]+' '+self.s['city'])+'/'
                try:
                    rows=parse_businesses(self.page(url))
                    # bounded checkpoint; do not silently describe truncation as complete enumeration
                    if len(rows)>40: self.limitation('Выдача ограничена первыми 40 business объектами на запрос')
                    self.cp['queue']=[dict(r,source_url=url) for r in rows[:40]]
                    self.cp['candidates']+=len(self.cp['queue'])
                except Unavailable as exc: self.limitation(str(exc)); self.reject('discovery_unavailable')
                self.cp['query_index']+=1; self.check()
                continue
            row=self.cp['queue'][0]; self.stage='cheap_filters'
            chain=str(row['chain'].get('id') or '')
            key=('chain:'+chain) if self.s['one_per_chain'] and chain else 'org:'+row['id']
            row_record={'name':row['name'],'site':official_site(row),'maps_url':maps_url(row),'key':key}
            reason=filter_reason(row,self.s)
            if key in self.cp['seen']: reason=reason or 'duplicate_in_run'
            if self.s['exclude_known'] and is_known(row_record,self.known): reason=reason or 'known'
            if not reason:
                self.stage='network_verification'
                if not chain:
                    network=[row]; url=row['source_url']
                    reason=filter_reason(row,self.s,1,False)
                else:
                    # City page, or unlocalized query for network scope. Never count ads/quantityInCity.
                    url=(root if self.s['branch_scope']=='city' else 'https://yandex.ru/maps/')+'search/'+quote(row['name'])+'/'
                    try:
                        network=verify_network(parse_businesses(self.page(url)),chain,self.s['city'],self.s['branch_scope'],self.s['active_only'])
                        # Include discovery observations only if matching chain and scope.
                        network=verify_network(network+[row],chain,self.s['city'],self.s['branch_scope'],self.s['active_only'])
                        reason=filter_reason(row,self.s,len(network),False)
                    except Unavailable as exc: reason='network_unavailable'; self.limitation(str(exc))
            if reason:
                self.reject(reason); self.cp['queue'].pop(0); self.check(); continue
            self.stage='contacts_reviews'; result=self.enrich(row,row_record,network,url)
            kind=self.s['contact_required']; found=bool(result['phones'] or result['emails'] or result['telegram']) if kind=='any' else bool(result[{'phone':'phones','email':'emails','telegram':'telegram'}[kind]])
            if not found: reason='contact_required'
            if self.s['active_only'] and 'closure_conflict' in result['reviews_check'].get('signals',[]): reason='closure_conflict'
            if reason:
                self.reject(reason); self.cp['queue'].pop(0); self.check(); continue
            self.cp['seen'].append(key)
            self.cp['pending_result']=result; self.stage='submit'; self.check(); self.flush_pending()
        return self.summary('limit_reached' if self.cp['accepted']>=self.s['limit'] else 'source_exhausted')
    def enrich(self,row,record,network,network_url):
        evidence=[{'url':row['source_url'],'kind':'selected_branch','checked_at':stamp()},{'url':network_url,'kind':'chain_matching_unique_addresses_minimum','checked_at':stamp()}]
        c={'phones':sorted(set(n for d in row['phones'] if isinstance(d,dict) for n in [phone(d.get('number',''))] if n)),'emails':[],'telegram':[],'notes':[]}
        site=record['site']
        if site:
            try:
                content=self.page(site); extracted=contacts(content,site)
                for k in c: c[k]=sorted(set(c[k]+extracted[k]))
                evidence.append({'url':site,'kind':'public_contacts','checked_at':stamp()})
                # Only real, relevant homepage links; three additional pages maximum.
                links=re.findall(r'<a\b[^>]*href=[\"\']([^\"\']+)[\"\'][^>]*>(.*?)</a>',content,re.I|re.S)
                ranked={}
                for href,label in links:
                    target=urljoin(site,html.unescape(href).strip()).split('#',1)[0]
                    parsed=urlparse(target)
                    label=norm(html.unescape(re.sub('<[^>]+>',' ',label)))
                    path=parsed.path.casefold()
                    if parsed.scheme not in ('http','https') or parsed.username or parsed.password: continue
                    if domain(target)!=domain(site) or target==site.split('#',1)[0]: continue
                    if re.search(r'catalog|каталог|линз|lens|\bhr\b|career|jobs?|recruit|vacanc|кадр|вакан|rent|аренд|procurement|purchase|закуп',path+' '+label): continue
                    if label in ('контакты','contacts','контактная информация') or re.search(r'/(contacts?|kontakty)(?:\.(?:aspx?|php|html?))?/?$',path): rank=0
                    elif re.search(r'/(partners?|cooperation|sotrudnichestvo|partneram)/?$',path) or re.search(r'сотруднич|партнер',label): rank=1
                    elif re.search(r'/(advertising|marketing|reklama)/?$',path) or re.search(r'реклам|маркетинг',label): rank=2
                    else: continue
                    ranked[target]=min(rank,ranked.get(target,rank))
                for target in sorted(ranked,key=ranked.get)[:3]:
                    try:
                        extracted=contacts(self.page(target),target)
                    except Unavailable as exc:
                        c['notes'].append('Страница контактов недоступна: '+target+'; '+str(exc)+'; повторов нет')
                        evidence.append({'url':target,'kind':'public_contacts_unavailable','checked_at':stamp()})
                        continue
                    for k in c: c[k]=sorted(set(c[k]+extracted[k]))
                    evidence.append({'url':target,'kind':'public_contacts','checked_at':stamp()})
            except Unavailable as exc:
                c['notes'].append('Сайт не ответил/недоступен, проверить вручную; повторов нет: '+str(exc))
                evidence.append({'url':site,'kind':'public_contacts_unavailable','checked_at':stamp()})
        reviews={'status':'disabled','sample_size':0,'signals':[]}
        if self.s['review_check']:
            review_url=record['maps_url'].rstrip('/')+'/reviews/'
            try: reviews=review_signals(self.page(review_url),row['id'])
            except Unavailable: reviews={'status':'unavailable','sample_size':0,'signals':[]}
            evidence.append({'url':review_url,'kind':'reviews_'+reviews['status'],'checked_at':stamp()})
        return {**record,'city':self.s['city'],'rating':row['rating'],'reviews':row['reviews'],'branches_min':len(network),'branches_exact':False,'branch_scope':self.s['branch_scope'],**c,'addresses':[r['address'] for r in network][:100], 'evidence':evidence,'reviews_check':reviews,'notes':c['notes']+['Подтвержденный минимум филиалов, не точное число сети','Рейтинг относится к выбранной слабой точке']}
    def summary(self,reason): return {k:self.cp[k] for k in ('fetched','candidates','rejected','accepted','reason_counts')}|{'reason':reason,'limitations':self.cp['limitations']}

def maps_url(row): return 'https://yandex.ru/maps/org/'+quote(row.get('seoname') or row['name'])+'/'+row['id']+'/'
def official_site(row):
    candidates=[row.get('site')]+[x.get('url') if isinstance(x,dict) else x for x in row.get('urls',[])]
    for x in candidates:
        if not isinstance(x,str): continue
        host=domain(x)
        if urlparse(x).scheme in ('http','https') and host and not any(host==h or host.endswith('.'+h) for h in ('yandex.ru','yastatic.net','2gis.ru','t.me','wa.me','vk.com')): return x
    return None
def norm(s): return re.sub(r'[^\w]+',' ',str(s).casefold().replace('ё','е')).strip()
def in_city(address,city):
    # Exact comma-delimited locality, never substring Moscow in Moscow oblast.
    return norm(city) in [norm(x) for x in address.split(',')]
def verify_network(rows,chain_id,city,scope,active_only=True):
    addresses={}
    for row in rows:
        if str(row['chain'].get('id',''))!=str(chain_id): continue
        if scope=='city' and not in_city(row['address'],city): continue
        if active_only and row.get('status') not in ('open','operating'): continue
        key=norm(row['address'])
        if key: addresses[key]=row
    return list(addresses.values())
def category_matches(requested,observed):
    requested=norm(requested); observed=norm(observed)
    aliases={'мебель':'мебель','стоматология':'стоматолог','ветклиника':'ветеринар','салоны красоты':'салон красоты','окна двери':'окна','кофейня':'кофейн'}
    needle=aliases.get(requested,requested)
    return needle in observed

def filter_reason(row,s,count=None,exact=False):
    if not in_city(row['address'],s['city']): return 'geography'
    if s['active_only'] and row.get('status') not in ('open','operating'): return 'activity_unverified'
    categories=' '.join(x.get('name','') if isinstance(x,dict) else str(x) for x in row.get('categories',[]))
    if s['categories'] and not any(category_matches(x,categories) for x in s['categories']): return 'category_unverified'
    searchable=row['name']+' '+categories
    if any(norm(x) in norm(searchable) for x in s['exclude_keywords']): return 'excluded_keyword'
    r=row['rating']; n=row['reviews']
    if r is None:
        if not s['include_unrated']: return 'unrated'
    elif not s['rating_min']<=r<=s['rating_max']: return 'rating'
    if n is None:
        if s['reviews_min']>0 or s['reviews_max'] is not None: return 'reviews_unverified'
    elif n<s['reviews_min'] or (s['reviews_max'] is not None and n>s['reviews_max']): return 'reviews'
    if count is not None:
        if count<s['branches_min']: return 'branches_min'
        if s['branches_max'] is not None:
            if not exact: return 'branches_exact_unverified'
            if count>s['branches_max']: return 'branches_max'
    return None

def domain(site):
    try: return (urlparse(site or '').hostname or '').casefold().removeprefix('www.')
    except ValueError: return ''
def identity(record):
    keys=set()
    if record.get('key'): keys.add(record['key'])
    if record.get('name'): keys.add('name:'+norm(record['name']))
    if domain(record.get('site')): keys.add('site:'+domain(record['site']))
    m=re.search(r'/org/(?:[^/]+/)?(\d+)', record.get('maps_url') or '')
    if m: keys.add('org:'+m[1])
    return keys

def known_from_rows(rows):
    if not rows: raise Unavailable('Sheets: пустая база без шапки; дедуп не проверен')
    headers={str(v).strip():i for i,v in enumerate(rows[0])}
    if not all(x in headers for x in ('Название','Сайт','Ссылка ЯК')): raise Unavailable('Sheets: обязательные заголовки не найдены')
    result=set()
    for row in rows[1:]:
        def cell(k):
            value=str(row[headers[k]]) if headers[k]<len(row) else ''
            if k in ('Сайт','Ссылка ЯК'):
                link=re.match(r'(?i)^=HYPERLINK\(\s*"([^"]+)"',value)
                if link: return link[1]
            return value
        result.update(identity({'name':cell('Название'),'site':cell('Сайт'),'maps_url':cell('Ссылка ЯК')}))
    return result

REQUIRED_SELECTED_HISTORY = (
    '20261018-192043/selected.json',
    '20261019-161417/selected.json',
    '20261020-2315-accessible20/selected.json',
    '20261020-local-franchise/selected.json',
)


def known_from_selected_history(root=None, *, required_paths=None):
    known = set()
    try:
        business_root = Path('C:/Users/coolf/tguserbot/.private/new-call-leads')
        root = Path(root) if root is not None else business_root
        if not root.is_dir():
            raise ValueError('missing history root')
        required = REQUIRED_SELECTED_HISTORY if required_paths is None else required_paths
        if not isinstance(required, (list, tuple)):
            raise ValueError('invalid required history paths')
        required = list(required)
        # A test-root override must never weaken the real business-root contract.
        if root.resolve() == business_root.resolve():
            required.extend(REQUIRED_SELECTED_HISTORY)
        paths = set()
        for relative in required:
            if (not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative
                    or any(part in ('', '.', '..') for part in relative.split('/'))):
                raise ValueError('unsafe required history path')
            paths.add(root / relative)
        def scan_error(error):
            raise error
        # Unlike rglob, walk's explicit error callback cannot silently skip a subtree.
        for directory, _, filenames in os.walk(root, onerror=scan_error):
            if 'selected.json' in filenames:
                paths.add(Path(directory) / 'selected.json')
        for path in sorted(paths):
            if path.stat().st_size > 5000000:
                raise ValueError('oversized history')
            rows = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(rows, list) or len(rows) > 10000:
                raise ValueError('invalid history')
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get('name'), str):
                    raise ValueError('invalid history row')
                if any(row.get(field) is not None and not isinstance(row[field], str) for field in ('key','site','maps_url')):
                    raise ValueError('invalid history identity')
                known.update(identity(row))
        return known
    except (OSError, ValueError, TypeError, RecursionError):
        raise Unavailable('История выданных подборок недоступна; дедуп не подтверждён') from None


def known_from_value_ranges(value_ranges):
    required = {'Заказчики', 'Резерв', 'Архив'}
    if not isinstance(value_ranges, list) or len(value_ranges) != len(required):
        raise Unavailable('Sheets: не подтверждены основной лист, резерв и архив')
    seen = set()
    known = set()
    for item in value_ranges:
        if not isinstance(item, dict) or not isinstance(item.get('range'), str):
            raise Unavailable('Sheets: некорректный диапазон дедупликации')
        title = item['range'].split('!', 1)[0].strip("'")
        if title not in required or title in seen:
            raise Unavailable('Sheets: повтор или неизвестный лист дедупликации')
        seen.add(title)
        known.update(known_from_rows(item.get('values')))
    if seen != required:
        raise Unavailable('Sheets: не подтверждены все листы дедупликации')
    return known


def is_known(record,known): return bool(identity(record)&known)

def phone(value):
    value=str(value)
    if '*' in value: return None
    digits=re.sub(r'\D','',value)
    if len(digits)==11 and digits[0] in '78': return '+7'+digits[1:]
    if value.startswith('+') and 10<=len(digits)<=15: return '+'+digits
    return None

def contacts(text,site):
    assert_page(text)
    rendered=re.sub(r'<(?:script|style|head)\b[^>]*>.*?</(?:script|style|head)>',' ',text,flags=re.I|re.S)
    if not html.unescape(re.sub('<[^>]+>',' ',rendered)).strip() and not re.search(r'<a\b[^>]*href=',rendered,re.I):
        raise Unavailable('HTTP 200: пустая оболочка сайта; контакты не проверены')
    out={'phones':[],'emails':[],'telegram':[],'notes':[]}
    for m in re.finditer(r'<a\b[^>]*href=[\"\']([^\"\']+)[\"\'][^>]*>(.*?)</a>',text,re.I|re.S):
        href=html.unescape(m[1]); label=norm(re.sub('<[^>]+>',' ',m[2]))
        if href.lower().startswith('mailto:'):
            email=href[7:].split('?')[0].strip()
            if re.search(r'hr|career|job|вакан|аренд|закуп', email+' '+label,re.I): continue
            if re.fullmatch(r'[\w.+-]+@[\w.-]+\.[a-zA-Zа-яА-Я]{2,}',email):
                before=re.split(r'</?(?:p|div|li|td|section)\b[^>]*>',text[max(0,m.start()-150):m.start()],flags=re.I)[-1]
                context=norm(html.unescape(re.sub('<[^>]+>',' ',before)))+' '+label
                role=('маркетинг' if re.search(r'маркетинг|marketing|реклам',context) else
                      'сотрудничество' if re.search(r'сотруднич|партнер|cooperation|partner',context) else
                      'общая' if re.search(r'общая|общий|general',context) else 'роль не уточнена')
                out['emails'].append(email.casefold()); out['notes'].append('Публичная почта '+email+': '+role)
                visible_label=html.unescape(re.sub('<[^>]+>',' ',m[2]))
                for shown in re.findall(r'(?<![\w.+-])([\w.+-]+@[\w.-]+\.[a-zA-Zа-яА-Я]{2,})(?![\w.-])',visible_label):
                    if shown.casefold()==email.casefold(): continue
                    if re.search(r'hr|career|job|вакан|аренд|закуп',shown,re.I): continue
                    if shown.casefold().endswith(('.png','.jpg','.svg','.webp','.js','.css')): continue
                    out['emails'].append(shown.casefold())
                    out['notes'].append('Несовпадение email: видимый '+shown+'; mailto '+email+'; '+site+'; проверить вручную')
        elif href.lower().startswith('tel:'):
            n=phone(href[4:])
            if n: out['phones'].append(n)
        elif re.fullmatch(r'https?://(?:t.me|telegram.me)/[a-zA-Z][\w]{3,31}/?',href):
            out['telegram'].append(href.replace('http:','https:'))
    # Visible text only, bounded local role context. Scripts/assets are not contacts.
    visible=re.sub(r'<(?:script|style)\b[^>]*>.*?</(?:script|style)>',' ',text,flags=re.I|re.S)
    for segment in re.split(r'</(?:p|div|li|td|section)>|<br\s*/?>',visible,flags=re.I):
        clean=html.unescape(re.sub('<[^>]+>',' ',segment))
        for match in re.finditer(r'(?<![\w.+-])([\w.+-]+@[\w.-]+\.[a-zA-Zа-яА-Я]{2,})(?![\w.-])',clean):
            email=match[1].casefold(); context=norm(clean[max(0,match.start()-60):match.end()+60])
            if email.endswith(('.png','.jpg','.svg','.webp','.js','.css')): continue
            if re.search(r'hr|career|job|вакан|аренд|закуп',email+' '+context,re.I): continue
            if any(x in context for x in ('почта','сотруднич','партнер','e mail','email','связ')):
                out['emails'].append(email); out['notes'].append('Публичная общая почта из видимого текста')
    for k in ('phones','emails','telegram'): out[k]=sorted(set(out[k]))[:20]
    return out

def review_signals(text,org_id=None):
    try: assert_page(text)
    except Blocked: return {'status':'blocked','sample_size':0,'signals':[]}
    decoder=json.JSONDecoder(); reviews=[]
    for m in re.finditer(r'"reviews"\s*:\s*\[',text):
        try:
            values,_=decoder.raw_decode(text[text.index('[',m.start()):])
            reviews.extend(x for x in values if isinstance(x,dict) and 'text' in x)
        except (ValueError,RecursionError): continue
    if org_id is not None: reviews=[r for r in reviews if str(r.get('businessId',''))==str(org_id)]
    if not reviews: return {'status':'unavailable','sample_size':0,'signals':[],'limitation':'SSR отзывы недоступны; оценка не выполнена'}
    dates={}; signals=[]
    for r in reviews:
        day=str(r.get('createdTime') or r.get('updatedTime') or '')[:10]
        if day: dates[day]=dates.get(day,0)+1
    if dates and max(dates.values())>=3: signals.append('same_day_cluster_in_sample')
    if len(reviews)>=5 and all(r.get('rating')==5 for r in reviews): signals.append('all_five_in_sample')
    if any(re.search(r'скидк.{0,40}отзыв|отзыв.{0,40}скидк',r['text'],re.I) for r in reviews): signals.append('customer_program_mention')
    if any(re.search(r'(давно|уже|навсегда)\s+закры|больше не работает',r['text'],re.I) for r in reviews): signals.append('closure_conflict')
    return {'status':'sample_only','sample_size':len(reviews),'signals':signals,'dates':dates,
        'limitation':'Выборка по релевантности; updatedTime может быть датой правки; сигналы не доказывает покупку отзывов или договор с подрядчиком'}


def public_url(url):
    parsed=urlparse(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:
        raise Unavailable('Некорректный публичный URL')
    try:
        addresses=socket.getaddrinfo(parsed.hostname,parsed.port or (443 if parsed.scheme=='https' else 80))
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise Unavailable('Локальные/частные адреса запрещены')
    except (OSError,ValueError) as exc: raise Unavailable('DNS публичного сайта недоступен') from exc
    return True

class PublicHTTP:
    def __init__(self,evidence_dir=None):
        self.last_maps=0; self.evidence_dir=Path(evidence_dir) if evidence_dir else None
    def get(self,url):
        public_url(url)
        maps=domain(url)=='yandex.ru'
        if maps:
            time.sleep(max(0,3.5-(time.monotonic()-self.last_maps)))
        try:
            proc=subprocess.run(['curl','-sS','-L','--max-redirs','4','--proto','=http,https','--proto-redir','=http,https','--connect-timeout','5','--max-time','15','--max-filesize','8000000','-A','Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0 Safari/537.36','-w','\n%{http_code}',url],capture_output=True,timeout=20)
        except (subprocess.TimeoutExpired,OSError) as exc: raise Unavailable('Ограниченный HTTP запрос не выполнен') from exc
        finally:
            if maps: self.last_maps=time.monotonic()
        content,_,status=proc.stdout.rpartition(b'\n')
        if self.evidence_dir:
            self.evidence_dir.mkdir(parents=True,exist_ok=True)
            key=hashlib.sha256(url.encode()).hexdigest()[:20]
            (self.evidence_dir/(key+'.html')).write_bytes(content)
            (self.evidence_dir/(key+'.json')).write_text(json.dumps({'url':url,'checked_at':stamp(),'http_status':status.decode('ascii','replace'),'curl_exit':proc.returncode,'bytes':len(content)},ensure_ascii=False),encoding='utf-8')
        if proc.returncode or status!=b'200': raise Unavailable('Публичный HTTP источник недоступен: статус '+status.decode('ascii','replace'))
        text=content.decode('utf-8','replace'); assert_page(text)
        return text

GOOGLE_PYTHON='C:/Users/coolf/AppData/Local/hermes/hermes-agent/venv/Scripts/python.exe'
TOKEN_PATH='C:/Users/coolf/AppData/Local/hermes/google_token.json'
SHEET_ID='1I4oH--n_9C-cmNB6JjOnvFwc6ViutCV6NDfk330eS6U'
from contextlib import contextmanager

def _google_doh_lookup(host):
    if host not in ('oauth2.googleapis.com','sheets.googleapis.com'):
        raise socket.gaierror(socket.EAI_AGAIN,'Google DNS host rejected')
    try:
        done=subprocess.run(['curl','--noproxy','*','--proto','=https','--fail','-sS',
            '--connect-timeout','3','--max-time','5','--max-filesize','65536',
            '--resolve','cloudflare-dns.com:443:1.1.1.1',
            '-H','Accept: application/dns-json',
            'https://cloudflare-dns.com/dns-query?name='+quote(host,safe='')+'&type=A'],
            capture_output=True,timeout=7)
        if done.returncode or len(done.stdout)>65536: raise ValueError('DNS failed')
        payload=json.loads(done.stdout)
        if payload.get('Status')!=0: raise ValueError('DNS failure status')
        ips=sorted({r['data'] for r in payload.get('Answer',[])
                    if isinstance(r,dict) and r.get('type')==1 and
                    r.get('name','').rstrip('.')==host and
                    isinstance(r.get('data'),str) and ipaddress.ip_address(r['data']).is_global})
        if not ips: raise ValueError('DNS no public addresses')
        return ips
    except (OSError,ValueError,TypeError,subprocess.TimeoutExpired):
        raise socket.gaierror(socket.EAI_AGAIN,'Google encrypted DNS unavailable') from None

@contextmanager
def google_dns_guard(lookup=None):
    """Scoped to isolated Google workers; never edits OS DNS/hosts or bypasses TLS.

    Normal DNS always wins. On DNS failure only, resolve the two fixed Google
    hosts through a bounded encrypted lookup. OAuth bytes still go directly to
    Google under the original TLS hostname; the resolver sees only DNS names.
    """
    original=socket.getaddrinfo; cache={}
    def guarded(host,port,family=0,type=0,proto=0,flags=0):
        try:
            return original(host,port,family,type,proto,flags)
        except socket.gaierror:
            if host not in ('oauth2.googleapis.com','sheets.googleapis.com') or port not in (443,'443'):
                raise
            if host not in cache:
                values=(lookup or _google_doh_lookup)(host)
                if not isinstance(values,list) or not values:
                    raise socket.gaierror(socket.EAI_AGAIN,'Google DNS backup unavailable')
                try:
                    if any(not isinstance(ip,str) or not ipaddress.ip_address(ip).is_global for ip in values):
                        raise ValueError('non-public DNS')
                except ValueError:
                    raise socket.gaierror(socket.EAI_AGAIN,'Google DNS backup rejected') from None
                cache[host]=values
            rows=[]
            for ip in cache[host]:
                try: rows.extend(original(ip,port,family,type,proto,flags))
                except socket.gaierror: pass
            if not rows: raise socket.gaierror(socket.EAI_AGAIN,'Google DNS family unavailable')
            return rows
    socket.getaddrinfo=guarded
    try: yield
    finally: socket.getaddrinfo=original

def read_sheets():
    env=os.environ.copy(); env.pop('PYTHONPATH',None); env['PYTHONIOENCODING']='utf-8'
    try:
        proc=subprocess.run([GOOGLE_PYTHON,str(Path(__file__).resolve()),'--sheets-read'],capture_output=True,text=True,encoding='utf-8',env=env,timeout=45)
        if proc.returncode: raise Unavailable('Sheets read-only база недоступна; дедуп не выполнен')
        values=json.loads(proc.stdout)
        if not isinstance(values,list) or any(not isinstance(x,str) for x in values): raise ValueError('invalid keys')
        return set(values) | known_from_selected_history()
    except (OSError,subprocess.TimeoutExpired,ValueError) as exc: raise Unavailable('Sheets read-only база недоступна; дедуп не выполнен') from exc

@google_dns_guard()
def sheets_read_native():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from urllib.request import Request as HTTPRequest, urlopen
    class BoundedRequest(Request):
        def __call__(self,*args,**kwargs):
            kwargs['timeout']=15
            return super().__call__(*args,**kwargs)
    creds=Credentials.from_authorized_user_file(TOKEN_PATH)
    if not creds.valid:
        creds.refresh(BoundedRequest())
        # Routine refresh only, no tokens in logs or outputs.
        target=Path(TOKEN_PATH); tmp=target.with_suffix('.refresh.tmp')
        tmp.write_text(creds.to_json(),encoding='utf-8'); os.replace(tmp,target)
    from urllib.parse import urlencode
    params=[('ranges',"'"+title+"'!A:Z") for title in ('Заказчики','Резерв','Архив')]
    params.append(('valueRenderOption','FORMULA'))
    url='https://sheets.googleapis.com/v4/spreadsheets/'+SHEET_ID+'/values:batchGet?'+urlencode(params)
    req=HTTPRequest(url,headers={'Authorization':'Bearer '+creds.token})
    with urlopen(req,timeout=20) as response: value_ranges=json.load(response).get('valueRanges')
    return known_from_value_ranges(value_ranges)

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sheets-read',action='store_true')
    parser.add_argument('--diagnostic',action='store_true',help='one real public discovery request; never emits leads')
    parser.add_argument('--query',default='мебель Москва')
    parser.add_argument('--evidence-dir',default=str(Path(__file__).parent/'lead_search_evidence'/'live'))
    args=parser.parse_args()
    if args.sheets_read:
        try: print(json.dumps(sorted(sheets_read_native()),ensure_ascii=False))
        except Exception: print('Sheets read failed (credential details suppressed)',file=sys.stderr); sys.exit(2)
    elif args.diagnostic:
        url='https://yandex.ru/maps/213/moscow/search/'+quote(args.query)+'/'
        result={'url':url,'checked_at':stamp(),'production_leads_emitted':0}
        try:
            text=PublicHTTP(args.evidence_dir).get(url); rows=parse_businesses(text)
            result.update(status='parsed',business_objects=len(rows),unique_org_ids=len({r['id'] for r in rows}),chain_ids=len({str(r['chain'].get('id')) for r in rows if r['chain'].get('id')}))
        except Unavailable as exc: result.update(status='blocked_or_unavailable',reason=str(exc))
        output=Path(args.evidence_dir); output.mkdir(parents=True,exist_ok=True)
        (output/'diagnostic.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False))
    else: parser.print_help()
