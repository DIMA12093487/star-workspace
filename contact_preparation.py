"""Resumable, bounded public contact preparation; injected guarded transport only.

No discovery/search, accounts, registration, browser, sends or storage ownership.
Source success means inspected bounded public document, NOT exhaustive contacts.
"""
import re
import time
from urllib.parse import urljoin, urlsplit

RELEVANT=re.compile(r'contacts?|contact\s+us|about|requisites|branches|контакт|связаться|реквизит|о[ -]компании|филиал',re.I)

def website_contact_priority(url):
    """Order admitted sources only; never erase unread work or reset its cap."""
    path=urlsplit(url).path.strip('/').casefold()
    contact=('contact','contacts','contact-us','kontakty','контакты','requisites','rekvizity','реквизиты')
    if path in contact or path in tuple('about/'+part for part in contact):return 0
    if path in ('about','about-us','company','o-kompanii','о-компании'):return 1
    if re.search(r'contact|requisit|branch|контакт|связаться|реквизит|филиал',path,re.I):return 2
    return 3

def official_site_candidates(raw, source_url=None):
    """Preserve all explicit official URLs, prefer a main root over ad landings.

    Never infer a registrable root or discover domains. Provenance is the exact
    Maps business object, not a page-wide link scrape or a search snippet.
    """
    import maps_reader as m
    urls=[raw.get('site')]+[x.get('url') if isinstance(x,dict) else x for x in raw.get('urls',[])]
    result=[]
    for url in urls:
        safe=m.safe_link(url)
        if safe and m.p.official_site({'site':safe,'urls':[]}) and m.p.domain(safe) not in ('vk.ru','vk.me','telegram.me','api.whatsapp.com','whatsapp.com'):
            if safe not in [item['url'] for item in result]:
                result.append(dict(url=safe,source_url=source_url,kind='explicit_maps_website'))
    def priority(item):
        parsed=urlsplit(item['url']);host=parsed.hostname or ''
        landing=bool(re.search(r'(^|\.)(partners?|franchise|b2b|go2market)\.',host,re.I))
        return (landing,parsed.path not in ('','/'),bool(parsed.query))
    return sorted(result,key=priority)

class SliceExpired(Exception):pass


def preparation_remaining(row):
    """Runnable work, distinct from terminal unavailable/limited diagnostics."""
    state=row.get('contact_preparation')
    if not state:
        return int(row.get('preparation_status') not in ('ready','partial'))
    if 'remaining' in state:return state['remaining']
    # Older checkpoints have no accounting: unavailable is already attempted.
    from social_contact_types import canonical_url, classify_url
    sources=state.get('sources',{})
    pending=set(state.get('queue',[])) | {u for u,e in sources.items() if e.get('status')=='pending'}
    for raw in row.get('telegram',[])+row.get('vk',[]):
        url=canonical_url(raw)
        if url and classify_url(url)!='vk' and url not in state.get('social_cache',{}) and sources.get(url,{}).get('status') not in ('ok','unavailable','limited'):
            pending.add(url)
    return len(pending)


def drain_contacts(row, **kwargs):
    """Sequential fresh slices; never retry terminal failures automatically.

    Every productive slice consumes a finite company-wide source allowance.
    A boundary expiring before any attempt is checkpointed, not spun forever.
    """
    retry=kwargs.pop('retry_unavailable',False)
    while True:
        before=sum(e.get('attempts',0) for e in row.get('contact_preparation',{}).get('sources',{}).values())
        prepare_contacts(row,retry_unavailable=retry,**kwargs)
        retry=False
        state=row['contact_preparation']
        if not state['remaining']:break
        after=sum(e.get('attempts',0) for e in state['sources'].values())
        if after<=before:
            state['stop_reason']='no_progress'
            if kwargs.get('persist'):kwargs['persist']()
            break
    return row

def prepare_contacts(row, *, fetch, check=None, retry_unavailable=False,
                     company_seconds=60, max_site_pages=4, max_social_pages=8, clock=time.monotonic, persist=None):
    import maps_reader as m
    from copy import deepcopy
    from social_contact_overlay import _field_locked
    locked={key:deepcopy(row.get(key)) for key in ('phones','emails','telegram','vk','whatsapp','social_contact_types','public_contact_details') if _field_locked(row,key)}
    from social_contact_types import canonical_url, is_vk_podcast_item, is_vk_message_endpoint
    from social_contact_enrichment import enrich_public_social_contacts,extract_public_social_contacts,_page_kind
    if type(retry_unavailable) is not bool:raise ValueError('retry_unavailable must be boolean')
    if not 1<=company_seconds<=300 or not 1<=max_site_pages<=8 or not 1<=max_social_pages<=20:raise ValueError('Invalid preparation bounds')
    for key in ('phones','emails','telegram','whatsapp','vk','evidence'):row.setdefault(key,[])
    state=row.setdefault('contact_preparation',dict(version=1,sources={},queue=[],visited=[],social_cache={},complete=False))
    if state.get('version')!=1:raise ValueError('Unsupported contact preparation state')
    sources=state['sources'];start=clock()
    for url in dict.fromkeys(row['vk']+list(sources)):
        messaging=is_vk_message_endpoint(url)
        if not messaging and not is_vk_podcast_item(url):continue
        reason='messaging_endpoint_not_public_source' if messaging else 'unsupported_content_item'
        entry=sources.setdefault(url,dict(family='social',status='pending',attempts=0,history=[]))
        if entry.get('status')!='not_applicable':
            entry.update(status='not_applicable',reason=reason,evaluated_at=m.p.stamp())
            entry.pop('error',None)
            entry['history'].append(dict(status='not_applicable',reason=entry['reason'],evaluated_at=entry['evaluated_at']))
        if messaging:
            identity=canonical_url(url)
            if identity:
                state['social_cache'][identity]=dict(html='',details=[],
                    kind=row.get('social_contact_types',{}).get(url,'unknown'),
                    status='not_applicable',reason=reason)
    state.pop('stop_reason',None)
    if retry_unavailable:
        for url,entry in sources.items():
            if entry['status']=='unavailable':
                entry['status']='pending'
                state['social_cache'].pop(url,None)
    def boundary():
        for key,value in locked.items():
            if value is None:row.pop(key,None)
            else:row[key]=deepcopy(value)
        if persist:persist()
        if check:check()
        if clock()-start>=company_seconds:raise SliceExpired()
    def get(url,family,parse=None):
        entry=sources.setdefault(url,dict(family=family,status='pending',attempts=0,history=[]))
        boundary()
        if entry['status'] in ('unavailable','limited'):raise m.p.Unavailable('Terminal source; explicit retry required')
        cap={'website':12,'social':20}.get(family)
        if cap and not entry['attempts'] and sum(e.get('attempts',0)>0 for e in sources.values() if e['family']==family)>=cap:
            entry.update(status='limited',error='Finite company source limit')
            raise m.p.Unavailable(entry['error'])
        entry['status']='pending';entry['attempts']+=1
        try:
            text=fetch(url)
            if not isinstance(text,str):raise m.p.Unavailable('Expected guarded public HTML')
            m.p.assert_page(text)
            decoded=parse(text) if parse else text
        except (m.p.Unavailable,m.p.Blocked,OSError,ValueError) as exc:
            entry.update(status='unavailable',checked_at=m.p.stamp())
            entry['error']=str(exc)[:240]
            entry['history'].append(dict(status='unavailable',checked_at=entry['checked_at'],error=str(exc)[:240]))
            raise m.p.Unavailable(str(exc)) from exc
        from public_social_fetch import PartialPublicDocument,NotApplicablePublicDocument
        if isinstance(decoded,NotApplicablePublicDocument):
            entry.update(status='not_applicable',reason=decoded.applicability_reason,kind=decoded.public_identity_kind,evaluated_at=m.p.stamp())
            entry.pop('error',None)
            entry.pop('partial_evidence',None)
            entry['history'].append(dict(status='not_applicable',reason=entry['reason'],kind=entry['kind'],evaluated_at=entry['evaluated_at']))
            return decoded
        if isinstance(decoded,PartialPublicDocument):
            entry.update(status='unavailable',checked_at=m.p.stamp(),error=decoded.error[:240],partial_evidence=True)
            entry['render_diagnostic']=decoded.render_diagnostic
            entry['history'].append(dict(status='unavailable',checked_at=entry['checked_at'],error=entry['error'],partial_evidence=True))
            return decoded
        entry.update(status='ok',checked_at=m.p.stamp())
        entry.pop('error',None)
        entry.pop('partial_evidence',None)
        entry.pop('render_diagnostic',None)
        entry['history'].append(dict(status='ok',checked_at=entry['checked_at']))
        row['evidence'].append(dict(kind='public_contact_preparation',url=url,checked_at=entry['checked_at']))
        return decoded
    def website_document(text,url):
        # Transport success alone does not prove the contact document usable.
        clean=re.sub(r'<!--.*?-->|<(script|style|head|template)\b[^>]*>.*?</\1\s*>',' ',text,flags=re.I|re.S)
        found=m.p.contacts(clean,url)
        anchors=m._ContactAnchors();anchors.feed(text);anchors.close()
        return found,anchors
    site=m.safe_link(row.get('site'))
    if site and site not in state['visited'] and site not in state['queue']:state['queue'].append(site)
    if retry_unavailable:
        for url,entry in sources.items():
            if entry['family']=='website' and entry['status']=='pending' and url not in state['queue']:state['queue'].append(url)
    cache={('public_social_contacts',url):entry for url,entry in state['social_cache'].items()}
    def social_fetch(url):
        def document(text):
            if urlsplit(url).hostname in ('vk.com','vk.ru'):
                from public_social_fetch import prepare_vk_document
                return prepare_vk_document(url,text,m.p.Unavailable)
            return text
        text=get(url,'social',document)
        # Save decoded response before helper cancellation boundary; no raw HTML.
        entry=dict(html='',details=extract_public_social_contacts(url,text),kind=_page_kind(url,text))
        if getattr(text,'error',None):entry.update(status='partial',error=text.error)
        if getattr(text,'applicability_reason',None):entry.update(status='not_applicable',reason=text.applicability_reason)
        state['social_cache'][url]=entry
        return text
    try:
        # Old snapshots lost urls[] when choosing the first (often advertising)
        # site. Re-read ONLY this exact existing identity, never a search/city.
        card=m.safe_link(row.get('maps_url'))
        if 'site_candidates' not in row and card and re.fullmatch(r'org:\d+',row.get('key','')) and m.p.domain(card)=='yandex.ru' and re.search(r'/org/(?:[^/]+/)?'+row['key'][4:]+r'/?$',urlsplit(card).path):
            if sources.get(card,{}).get('status') not in ('ok','unavailable'):
                try:
                    text=get(card,'maps_identity')
                    matches=[raw for raw in m.parse_businesses(text,include_promoted=True) if str(raw['id'])==row['key'][4:]]
                    if not matches:raise m.p.Unavailable('Exact organization absent from public card')
                    row['site_candidates']=official_site_candidates(matches[0],card)
                except m.p.Unavailable as exc:
                    entry=sources[card];entry['status']='unavailable';entry['error']=str(exc)[:240]
                    entry['history'].append(dict(status='unavailable',error=str(exc)[:240],checked_at=m.p.stamp()))
        candidates=[item.get('url') if isinstance(item,dict) else item for item in row.get('site_candidates',[])]
        # Existing site remains intact and is still inspected after explicit
        # main candidates. No guessed parent-domain request is introduced.
        for candidate in reversed(candidates):
            candidate=m.safe_link(candidate)
            if candidate and candidate not in state['visited']:
                if candidate in state['queue']:state['queue'].remove(candidate)
                state['queue'].insert(0,candidate)
        site_attempts=0
        while state['queue']:
            boundary()
            if site_attempts>=max_site_pages:break
            # Stable order also applies to resumed/discovered frontiers. Explicit
            # official candidates retain precedence; deeper about pages do not.
            state['queue'].sort(key=lambda target:-1 if target==site or target in candidates else website_contact_priority(target))
            url=state['queue'][0]
            site_attempts+=1
            try:found,anchors=get(url,'website',lambda text:website_document(text,url))
            except m.p.Unavailable:
                state['queue'].pop(0)
                if url not in state['visited']:state['visited'].append(url)
                continue
            for field in ('phones','emails'):
                row[field]=sorted(set(row[field]+found.get(field,[])))
            for href,label in anchors.anchors:
                link=m.social_link(href)
                if link:
                    host=m.p.domain(link)
                    for field,hosts in [('telegram',('t.me','telegram.me')),('vk',('vk.com','vk.ru','vk.me')),('whatsapp',('wa.me','api.whatsapp.com','whatsapp.com'))]:
                        if host in hosts and (canonical_url(link) if field in ('telegram','vk') else m.valid_public_channel(link,field)) and link not in row[field]:row[field].append(link)
                if not href or href.startswith('#') or not RELEVANT.search(href+' '+label):continue
                target=m.safe_link(urljoin(url,href).split('#',1)[0])
                if target and urlsplit(target).netloc==urlsplit(url).netloc and target not in state['visited'] and target not in state['queue']:state['queue'].append(target)
            state['queue'].pop(0)
            if url not in state['visited']:state['visited'].append(url)
        # Legacy settings do not suppress inspection of already published TG/VK.
        if row['telegram'] or row['vk']:
            enrich_public_social_contacts(row,social_fetch,cache,check=boundary,
                unavailable=(m.p.Unavailable,OSError,ValueError),max_urls=max_social_pages)
    except SliceExpired:
        state['stop_reason']='company_budget'
    finally:
        # Include cache populated on an interrupted successful social response.
        for (_,url),entry in cache.items():
            state['social_cache'][url]=dict(entry,html='')
        unresolved=[canonical_url(u) for u in row['telegram']+row['vk'] if canonical_url(u) and canonical_url(u) not in state['social_cache'] and sources.get(canonical_url(u),{}).get('status') not in ('unavailable','limited') and not (canonical_url(u).startswith('https://vk.com/id') and canonical_url(u)[len('https://vk.com/id'):].isdigit())]
        for url in state['queue']:
            sources.setdefault(url,dict(family='website',status='pending',attempts=0,history=[]))
        for url in unresolved:
            sources.setdefault(url,dict(family='social',status='pending',attempts=0,history=[]))
        for family,cap in (('website',12),('social',20)):
            if sum(e.get('attempts',0)>0 for e in sources.values() if e['family']==family)>=cap:
                for entry in sources.values():
                    if entry['family']==family and entry['status']=='pending' and not entry['attempts']:
                        entry.update(status='limited',error='Finite company source limit')
        state['queue'][:]=[u for u in state['queue'] if sources[u]['status']=='pending']
        state['attempted']=sum(e.get('attempts',0)>0 for e in sources.values())
        state['remaining']=sum(e['status']=='pending' for e in sources.values())
        state['unavailable']=sum(e['status']=='unavailable' for e in sources.values())
        state['limited_count']=sum(e['status']=='limited' for e in sources.values())
        state['total']=len(sources)
        state['attempts_exhausted']=not state['remaining']
        state['website']='not_discovered' if not site else 'bounded'
        state['social']='not_discovered' if not row['telegram'] and not row['vk'] else 'bounded'
        state['not_applicable']=sum(e['status']=='not_applicable' for e in sources.values())
        state['complete']=not state['remaining'] and all(e['status'] in ('ok','not_applicable') for e in sources.values())
        state['limited']=bool(state['remaining'] or state['limited_count'])
        if state['complete']:state.pop('stop_reason',None)
        state['checked_at']=m.p.stamp()
        for key,value in locked.items():
            if value is None:row.pop(key,None)
            else:row[key]=value
        state['elapsed_seconds']=round(state.get('elapsed_seconds',0)+max(0,clock()-start),3)
        if persist:persist()
    return row
