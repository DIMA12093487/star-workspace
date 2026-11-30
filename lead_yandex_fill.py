"""Read one exact public Yandex Maps organization; no storage writes."""
import re
import base64, hashlib, hmac, json, secrets, time
from urllib.parse import unquote, urlsplit

HOSTS={'yandex.ru','www.yandex.ru','yandex.com','www.yandex.com'}
CARD=re.compile(r'^/maps/(?:\d+/[^/]+/)?org/(?:[^/]+/)?([0-9]{1,20})/?$')
_KEY=secrets.token_bytes(32)


def seal(data):
    raw=json.dumps([int(time.time()),data],ensure_ascii=True,allow_nan=False).encode()
    return base64.urlsafe_b64encode(raw).decode()+'.'+hmac.new(_KEY,raw,hashlib.sha256).hexdigest()


def unseal(token):
    if not isinstance(token,str) or len(token)>16000:raise ValueError('Invalid Maps preview')
    try:
        enc,mac=token.split('.')
        raw=base64.b64decode(enc,altchars=b'-_',validate=True)
        if not hmac.compare_digest(mac,hmac.new(_KEY,raw,hashlib.sha256).hexdigest()):raise ValueError()
        stamp,data=json.loads(raw)
        if not 0<=time.time()-stamp<=3600:raise ValueError()
        return data
    except (ValueError,TypeError):raise ValueError('Invalid or expired Maps preview') from None


def metrics(row,ident):
    r,v=row.get('rating'),row.get('reviews')
    r=r if type(r) in (float,int) and 0<r<=5 else None
    v=v if type(v) is int and 0<=v<=1_000_000_000 and (r is not None or v>0) else None
    evidence=row.get('network_count_evidence'); evidence=evidence if isinstance(evidence,dict) else {}
    scope=evidence.get('scope'); city=clean(evidence.get('city'),200)
    minimum=evidence.get('observed_city_minimum'); exact=evidence.get('exact_city_count')
    branches=None
    if scope in ('city','moscow_region') and city:
        if type(exact) is int and exact>0 and evidence.get('completeness')=='complete':branches=dict(count=exact,exact=True,scope=scope,city=city)
        elif type(minimum) is int and minimum>1:branches=dict(count=minimum,exact=False,scope=scope,city=city)
    if not branches and clean(row.get('address'),500):
        branches=dict(count=1,exact=False,scope=None,city=clean(row.get('city'),200))
    return dict(url='https://yandex.ru/maps/org/'+ident+'/',address=clean(row.get('address'),500),rating=r,reviews=v,branches=branches)


CHANNEL_FIELDS={'phones':'phone','emails':'email','telegram':'telegram','whatsapp':'whatsapp','vk':'vk'}


def phone_key(value):
    digits=re.sub(r'\D','',value)
    if len(digits)==11 and digits[0]=='8':digits='7'+digits[1:]
    return digits


def contact_key(kind,value):
    if kind=='phones':return phone_key(value)
    if kind=='emails':return value.casefold()
    if value.startswith('@'):return value[1:].casefold()
    url=urlsplit(value);path=url.path.strip('/').casefold()
    if kind=='whatsapp' and url.query.startswith('phone='):return url.query[6:]
    return path or value.casefold()


def merged_contacts(kind,*groups):
    seen=set();result=[]
    for group in groups:
        for value in group if isinstance(group,list) else []:
            if not isinstance(value,str):continue
            try:key=contact_key(kind,value)
            except ValueError:continue
            if key and key not in seen:seen.add(key);result.append(value)
    return result


def public_contacts(row):
    from messages_workspace import validate_endpoint
    out={k:[] for k in CHANNEL_FIELDS}
    def add(kind,value):
        if not isinstance(value,str) or len(value)>400 or len(out[kind])>=5:return
        if kind=='phones':
            if not re.fullmatch(r'\+?[0-9 ()-]{7,32}',value):return
            digits=phone_key(value)
            if not 10<=len(digits)<=15 or not (value.startswith('+') or len(digits)==11 and digits.startswith('7')):return
            value='+'+digits
        else:
            try:validate_endpoint(CHANNEL_FIELDS[kind],value)
            except (ValueError,TypeError):return
        out[kind]=merged_contacts(kind,out[kind],[value])
    for kind in CHANNEL_FIELDS:
        for raw in row.get(kind,[]) or []:
            add(kind,raw.get('number') if kind=='phones' and isinstance(raw,dict) else raw)
    for raw in row.get('urls',[]) or []:
        value=raw.get('url') if isinstance(raw,dict) else raw
        if not isinstance(value,str):continue
        if value.startswith('mailto:'):add('emails',unquote(value[7:].split('?',1)[0]))
        else:
            for kind in ('telegram','whatsapp','vk'):add(kind,value)
    return {k:v for k,v in out.items() if v}


def merge_cards(old,new):
    if not old:return new
    if old['url']!=new['url']:raise ValueError('Maps organization changed')
    result={**new,**{k:v for k,v in old.items() if v is not None and v!=''}}
    b,n=old.get('branches'),new.get('branches')
    if n and (not b or not b.get('exact') and (n['exact'] or n['count']>b['count'])):result['branches']=n
    result['contacts']={k:merged_contacts(k,old.get('contacts',{}).get(k),new.get('contacts',{}).get(k)) for k in CHANNEL_FIELDS}
    return result


def response(fields,source,row,ident):
    card=metrics(row,ident)
    card['contacts']=public_contacts(row)
    return dict(fields=fields,source=source,card=card,card_token=seal(card))


def card_ref(value):
    if not isinstance(value,str) or not 1<=len(value)<=2048 or any(c.isspace() or ord(c)<32 for c in value):raise ValueError('Expected full Maps organization URL')
    url=urlsplit(value)
    if url.scheme!='https' or url.netloc.lower() not in HOSTS or '\\' in url.path:raise ValueError('Expected HTTPS Maps organization URL')
    match=CARD.fullmatch(url.path)
    if not match:raise ValueError('Expected direct organization link')
    return match[1], 'https://yandex.ru'+url.path.rstrip('/')+'/'


def clean(text,limit):
    return ' '.join(text.split())[:limit] if isinstance(text,str) else ''


def fields(row):
    return {k:v for k,n in [('name',300),('address',500),('city',200),('category',300),('site',2048)] if (v:=clean(row.get(k),n))}


def lookup(workspace,url):
    ident,target=card_ref(url)
    from messages_workspace import saved_points
    for job in sorted(workspace.jobs_reader(),key=lambda j:str(j.get('created_at') or ''),reverse=True):
        try: source,rows=saved_points(job)
        except ValueError: continue
        if source!='yandex': continue
        for row in rows:
            if row['key']=='org:'+ident:
                data=fields(row)
                if data.get('address'):return response(data,'saved',row,ident)
    import maps_reader as m
    class CardReader(m.SafeHTTP):
        def _hop(self,link,started,maps):
            try: same=card_ref(link)[0]==ident
            except ValueError: same=False
            if not same: raise m.p.Unavailable('Unexpected card redirect')
            return super()._hop(link,started,maps)
    text=CardReader().get(target)
    rows=[r for r in m.parse_businesses(text,include_promoted=True,include_geography=True) if r['id']==ident]
    signatures={(r.get('name'),r.get('address')) for r in rows}
    if not rows or len(signatures)!=1: raise LookupError('Exact card not found')
    row=rows[0]
    category=', '.join(v for x in row.get('categories',[]) if (v:=clean(x.get('name') if isinstance(x,dict) else x,150)))
    data=fields(dict(name=row.get('name'),address=row.get('address'),city=row.get('city'),category=category,site=m.advertised_site(row)))
    if not data.get('name') or not data.get('address'):raise LookupError('Missing organization data')
    return response(data,'maps',row,ident)
