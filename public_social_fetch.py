"""Bounded anonymous public social reads. No login profile, inbox, join or sends.

VK's public React page is expanded using only the actual community info and
contacts controls. Only public description/contact sections leave the browser;
feed, sidebar, session data and cookies are never persisted. Browser contexts are
new/anonymous and disposed after each bounded batch. Cache is explicit SQLite.
"""
import asyncio
import json
import re
import sqlite3
import ipaddress
import socket
import ssl
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from bs4 import BeautifulSoup
from social_contact_types import canonical_url, classify_page

VK_CONTACTS = '[data-testid="community-info-contacts"], [data-testid="community-contacts-modal"], [data-testid="group-contacts-modal"], [role="dialog"][aria-label="Контакты"], .group_contacts'
VK_INFO = '[data-testid="community-info-modal"]'
VK_MORE = ('[data-testid="group-info-more-info"] [data-testid="open_full_info_modal"], '
           '[data-testid="group-info-more-info"]:not(:has([data-testid="open_full_info_modal"]))')
VK_INLINE = '[data-testid="group-info-description"], [data-testid="group-info-site"]'
VK_PUBLIC = ('[data-testid="community-info-description"], [data-testid="community-info-status"], '
             '[data-testid="community-info-phone"], [data-testid="community-info-email"], '
             '[data-testid="community-info-links"], .group_info, .group_description, '+VK_CONTACTS)


class NotApplicablePublicDocument(str):
    """Proven personal identity, not an inspected company contact document."""
    def __new__(cls,kind='vk',reason='personal_profile_not_community_source'):
        if kind!='vk' or reason!='personal_profile_not_community_source':raise ValueError('Invalid public applicability proof')
        value=super().__new__(cls,'')
        value.public_identity_kind=kind
        value.applicability_reason=reason
        return value


class PartialPublicDocument(str):
    """Readable scoped evidence, explicitly NOT a successful complete read."""
    def __new__(cls, html, error, diagnostic=None):
        value=super().__new__(cls, html)
        value.error=error
        value.render_diagnostic=diagnostic or {}
        return value


def prepare_vk_document(url, html, unavailable_type):
    """One ordinary anonymous render for a VK JS shell; never for a denial.

    Caller must perform its existing HTTP/challenge guard first. No persistent
    browser profile or cache is opened. Unknown/partial reads remain unavailable.
    """
    identity=public_destination(url)
    if urlsplit(identity).hostname not in ('vk.com','vk.ru'):
        return html
    if classify_page(identity,html)=='vk':
        return NotApplicablePublicDocument()
    soup=BeautifulSoup(html[:8_000_000], 'html.parser')
    inline=bool(soup.select_one('[data-testid="group-info-more-info"]')) and any(n.get_text(' ',strip=True) for n in soup.select(VK_INLINE))
    if not soup.select_one('[data-testid="group-info-more-info"]') and any(n.get_text(' ',strip=True) for n in soup.select(VK_PUBLIC)):
        return html
    class MemoryCache:
        def get(self, key): return None
        def put(self, key, value): pass
    def render():
        # Create the coroutine, loop and anonymous browser on their owning thread.
        return asyncio.run(fetch_vk_pages([identity], MemoryCache(), concurrency=1))[identity]
    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            result=render()
        else:
            # Sync Playwright can leave its loop running on this coordinator.
            # One call-scoped worker; shutdown joins on both success and failure.
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='vk-public-render') as executor:
                result=executor.submit(render).result()
    except Exception as exc:
        if inline:
            return PartialPublicDocument(scoped_public_html(html), 'Public VK anonymous renderer unavailable: '+type(exc).__name__)
        raise unavailable_type('Public VK anonymous renderer unavailable: '+type(exc).__name__) from exc
    if result.get('status')=='not_applicable' and result.get('kind')=='vk':
        return NotApplicablePublicDocument()
    if result.get('status')!='checked' or not result.get('html'):
        if result.get('status')=='partial' and result.get('html'):
            return PartialPublicDocument(result['html'], result.get('error','Public VK expansion incomplete'),result.get('diagnostic'))
        if inline:
            return PartialPublicDocument(scoped_public_html(html), result.get('error','Public VK expansion incomplete'),result.get('diagnostic'))
        raise unavailable_type('Public VK anonymous render unavailable: '+result.get('error',result.get('status','unknown')))
    return result['html']

def public_destination(url):
    result = canonical_url(url)
    if not result:
        raise ValueError('Only a validated public Telegram/VK identity is allowed')
    return result


def scoped_public_html(html):
    soup = BeautifulSoup(html[:8_000_000], 'html.parser')
    selectors = ('title, link[rel=canonical], script[type="application/ld+json"], '
                 '.tgme_page_extra, .tgme_page_description, .tgme_action_button, .tgme_action_button_new, '
                 '[data-testid="group-info-more-info"], '
                 '[data-testid="community-info-description"], [data-testid="community-info-status"], '
                 '[data-testid="community-info-phone"], [data-testid="community-info-email"], '
                 '[data-testid="community-info-links"], .group_info, .group_description, '+VK_INLINE+', '+VK_CONTACTS)
    selected = soup.select(selectors)
    selected_ids = {id(n) for n in selected}
    parts=[]
    for node in selected:
        if any(id(p) in selected_ids for p in node.parents): continue
        for bad in node.select('script:not([type="application/ld+json"]),style,iframe,object,input,form,svg'):
            bad.decompose()
        parts.append(str(node))
    return '<html><head><meta charset="utf-8"></head><body>'+''.join(parts)+'</body></html>'


async def wait_vk_public_content(page):
    """Wait for actual public fields after hydration, never title/More alone."""
    await page.wait_for_function(
        "selector => [...document.querySelectorAll(selector)].some(n => n.textContent.trim())",
        arg=VK_PUBLIC, timeout=12000)


class PublicPageCache:
    def __init__(self, path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(str(self.path)) as con:
            con.execute('CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, result TEXT NOT NULL, checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
    def get(self,url):
        with sqlite3.connect(str(self.path)) as con:
            row=con.execute('SELECT result FROM pages WHERE url=?',(public_destination(url),)).fetchone()
        return json.loads(row[0]) if row else None
    def put(self,url,result):
        with sqlite3.connect(str(self.path)) as con:
            con.execute('INSERT INTO pages(url,result) VALUES (?,?) ON CONFLICT(url) DO UPDATE SET result=excluded.result,checked_at=CURRENT_TIMESTAMP',(public_destination(url),json.dumps(result,ensure_ascii=False)))


def _vk_navigation_url(identity):
    """Use VK's observed official redirect target, keeping source/cache identity."""
    parsed=urlsplit(identity)
    if parsed.scheme=='https' and parsed.hostname=='vk.com':
        candidate=parsed._replace(netloc='vk.ru').geturl()
        if canonical_url(candidate)==identity:
            return candidate
    return identity


def _safe_render_failure(exc, phase):
    """Useful transport/lifecycle category without URLs or raw messages."""
    message=str(exc)
    network=re.search(r'\bnet::ERR_[A-Z0-9_]+\b',message)
    denial=re.search(r'PublicContentHTTP(?:403|429)|PublicContentAPI(?:14|29)',message)
    if denial:reason=denial.group(0)
    elif network: reason=network.group(0)
    elif 'Execution context was destroyed' in message: reason='ExecutionContextDestroyed'
    elif 'Target page, context or browser has been closed' in message: reason='TargetClosed'
    elif 'Connection closed while reading from the driver' in message: reason='DriverConnectionClosed'
    elif 'Cannot switch to a different thread' in message: reason='ThreadOwnership'
    else: reason=type(exc).__name__
    return f'{phase}:{reason}'


class TransportUnavailable(RuntimeError):
    """No safe, TLS-verified anonymous VK transport is available."""


async def select_ephemeral_vk_transport(url, *, resolve=None, connect=None, total_timeout=5.0):
    """Fresh OS DNS + certificate-verified TLS only; no HTTP or stored identity.

    Injected async resolver/connector are offline test seams. Validate the entire
    DNS answer before any connection. Prefer IPv4 when present, otherwise IPv6;
    try at most three answers, each for at most 1.5s within one total deadline.
    """
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.hostname!='vk.ru' or parsed.port not in (None,443) or parsed.username is not None or parsed.password is not None:
        raise TransportUnavailable('transportUnavailable:exact_vk_ru_https_required')
    loop=asyncio.get_running_loop()
    deadline=loop.time()+min(5.0,max(0.001,total_timeout))
    resolve=resolve or loop.getaddrinfo
    connect=connect or asyncio.open_connection
    try:
        answers=await asyncio.wait_for(resolve('vk.ru',443,type=socket.SOCK_STREAM),max(0.001,deadline-loop.time()))
        addresses=[]
        for family, _, _, _, sockaddr in answers:
            address=ipaddress.ip_address(sockaddr[0])
            if family not in (socket.AF_INET,socket.AF_INET6) or not address.is_global or '%' in str(address):
                raise ValueError('Nonpublic DNS answer')
            if (address.version==4)!=(family==socket.AF_INET):
                raise ValueError('DNS family mismatch')
            if str(address) not in addresses: addresses.append(str(address))
        if not addresses: raise ValueError('Empty DNS answer')
    except Exception as exc:
        raise TransportUnavailable('transportUnavailable:dns_invalid_or_unavailable') from exc
    ipv4=[a for a in addresses if ipaddress.ip_address(a).version==4]
    candidates=(ipv4 or addresses)[:3]
    tls=ssl.create_default_context()
    for address in candidates:
        remaining=deadline-loop.time()
        if remaining<=0: break
        try:
            _, writer=await asyncio.wait_for(
                connect(address,443,ssl=tls,server_hostname='vk.ru',ssl_handshake_timeout=min(1.5,remaining)),
                min(1.5,remaining))
        except (OSError,TimeoutError):
            continue
        # No HTTP data is sent. Dispose this health-check socket immediately.
        writer.close()
        return address
    raise TransportUnavailable('transportUnavailable:no_verified_tls_candidate')


async def fetch_vk_pages(urls, cache, *, concurrency=3, progress=None):
    """Read a finite VK batch anonymously, resume cache, no write requests."""
    validated=[public_destination(u) for u in urls]
    if any('vk.' not in urlsplit(u).hostname for u in validated):
        raise ValueError('VK batch contains non-VK URL')
    results={}
    if not validated: return results
    try:
        address=await select_ephemeral_vk_transport(_vk_navigation_url(validated[0]))
    except TransportUnavailable as exc:
        for url in validated:
            existing=cache.get(url)
            result=existing if existing is not None else {'url':url,'html':'','status':'unavailable','expanded':False,'error':str(exc)}
            results[url]=result
            if progress: progress(url,result)
        return results
    # The exact host only, in this newly launched anonymous browser. Keep TLS,
    # original URL/SNI and all existing route/identity guards unchanged.
    target='['+address+']' if ':' in address else address
    launch_args=['--host-resolver-rules=MAP vk.ru '+target]
    from playwright.async_api import async_playwright, TimeoutError as BrowserTimeout
    semaphore=asyncio.Semaphore(concurrency)
    async with async_playwright() as p:
        browser=await p.chromium.launch(channel='chrome',headless=True,args=launch_args)
        context=await browser.new_context(locale='ru-RU',viewport={'width':1280,'height':900},accept_downloads=False)
        content_stop={'status':None}
        async def guard(route):
            req=route.request
            parsed=urlsplit(req.url)
            if content_stop['status'] is not None:return await route.abort()
            # Optional observed telemetry is never needed for public content.
            # Block before traffic; do not turn its refusal into a page failure.
            if parsed.hostname in ('stats.vk-portal.net','sdk-api.apptracer.ru','privacy-cs.mail.ru'):
                return await route.abort()
            # Anonymous public page only. Block all non-read requests, including
            # reactions, follow, messaging and POST-based service calls.
            # Decode forms only for the two exact read-only form endpoints.
            # Unrelated telemetry POSTs can be binary/gzipped: Request.post_data
            # decodes all bytes as UTF-8 and would crash the route callback.
            fields={}
            form_read=(req.method=='POST' and (
                (parsed.hostname in ('vk.ru','vk.com') and parsed.path=='/al_index.php')
                or (parsed.hostname=='login.vk.ru' and parsed.path=='/')))
            if form_read:
                raw=req.post_data_buffer or b''
                if len(raw)>65536:return await route.abort()
                try:fields=parse_qs(raw.decode('utf-8'),max_num_fields=32)
                except (UnicodeDecodeError,ValueError):return await route.abort()
            # VK transports this public modal read over POST. Explicit
            # allowlist, not a generic permission for VK API operations.
            modal_read=(req.method=='POST' and parsed.hostname in ('vk.ru','vk.com')
                        and parsed.path=='/al_index.php' and fields.get('act')==['modals'])
            anonymous_page=(req.method=='POST' and parsed.hostname=='login.vk.ru' and parsed.path=='/'
                            and set(fields)=={'anonymous_token','app_id','client_id','client_secret','isApiOauthAnonymEnabled','scopes','version'})
            public_info=(req.method=='POST' and parsed.hostname in ('web.api.vk.ru','api.vk.ru')
                         and parsed.path in ('/method/groups.getById','/method/groups.getContentForTabs','/method/users.get'))
            if (req.method not in ('GET','HEAD') and not (modal_read or anonymous_page or public_info)) or parsed.scheme not in ('http','https'):
                return await route.abort()
            if req.resource_type in ('image','font','media'): return await route.abort()
            if req.is_navigation_request() and req.frame==req.frame.page.main_frame:
                if (parsed.hostname or '').lower() not in ('vk.com','www.vk.com','vk.ru','www.vk.ru','m.vk.com','m.vk.ru','vk.me'):
                    return await route.abort()
            return await route.continue_()
        await context.route('**/*',guard)
        async def one(url):
            existing=cache.get(url)
            if existing is not None:
                results[url]=existing
                return
            async with semaphore:
                page=await context.new_page()
                result={'url':url,'html':'','status':'unavailable','expanded':False,'diagnostic':{'public_responses':{},'script_errors':[]}}
                diagnostic=result['diagnostic']
                async def observe_public_response(response):
                    parsed=urlsplit(response.url)
                    content_host=parsed.hostname in ('vk.com','vk.ru','web.api.vk.ru','api.vk.ru')
                    if content_host and response.status in (403,429) and content_stop['status'] is None:content_stop['status']='HTTP'+str(response.status)
                    if parsed.hostname in ('web.api.vk.ru','api.vk.ru') and parsed.path in ('/method/groups.getById','/method/groups.getContentForTabs','/method/users.get'):
                        diagnostic['public_responses'][parsed.path]=response.status
                        if response.status==200:
                            try:
                                payload=await response.json()
                                error=payload.get('error') if isinstance(payload,dict) else None
                                if isinstance(error,dict) and error.get('error_code') in (14,29) and content_stop['status'] is None:
                                    content_stop['status']='API'+str(error['error_code'])
                            except Exception:pass
                page.on('response',observe_public_response)
                page.on('pageerror',lambda exc: diagnostic['script_errors'].append(_safe_render_failure(exc,'script')) if len(diagnostic['script_errors'])<4 else None)
                phase='navigation'
                try:
                    response=await page.goto(_vk_navigation_url(url),wait_until='domcontentloaded',timeout=35000)
                    if response is None or response.status>=400:
                        raise ValueError('Public VK HTTP '+str(response.status if response else 'unknown'))
                    from page_validation import assert_public_page
                    assert_public_page(await page.content(), ValueError)
                    if canonical_url(page.url.split('?',1)[0].split('#',1)[0])!=url:
                        raise ValueError('Unexpected identity/auth redirect')
                    if content_stop['status'] is not None:raise ValueError('PublicContent'+str(content_stop['status']))
                    if classify_page(url,await page.content())=='vk':
                        result.update(status='not_applicable',kind='vk',reason='personal_profile_not_community_source')
                        cache.put(url,result)
                        results[url]=result
                        if progress:progress(url,result)
                        return
                    phase='hydration'
                    button=page.locator(VK_MORE)
                    # A server-rendered More button exists before React binds
                    # its action: clicking it then succeeds but does nothing.
                    # Require the public control's actual handler, not presence.
                    try:
                        await page.wait_for_function(
                            "({more,publicFields}) => { const b=document.querySelector(more); if (b) return !b.disabled && Object.keys(b).some(k => k.startsWith('__reactProps$') && typeof b[k]?.onClick === 'function'); return [...document.querySelectorAll(publicFields)].some(n => n.textContent.trim()); }",
                            arg={'more':VK_MORE,'publicFields':VK_PUBLIC}, timeout=18000)
                    except BrowserTimeout: pass
                    if await button.count() and await button.first.is_visible():
                        # Hover can replace/preload this React control. Resolve
                        # its live handler after the pointer transition, not in
                        # the same move-and-click action against the SSR node.
                        await button.first.hover(timeout=4000)
                    diagnostic['handler_ready']=bool(await button.count() and await button.first.is_visible() and await button.first.evaluate("b => !b.disabled && Object.keys(b).some(k => k.startsWith('__reactProps$') && typeof b[k]?.onClick === 'function')"))
                    if diagnostic['handler_ready']:
                        phase='expansion'
                        await button.first.click(timeout=4000)
                        try:
                            await page.locator(VK_INFO).wait_for(state='visible',timeout=12000)
                            result['expanded']=True
                        except BrowserTimeout: pass
                        if (not result['expanded'] and content_stop['status'] is None
                            and not parse_qs(urlsplit(page.url).query).get('w')
                            and canonical_url(page.url.split('?',1)[0].split('#',1)[0])==url):
                            # One ordinary keyboard activation only when the
                            # pointer action received no modal acknowledgement.
                            # Never repeat after a content denial/challenge.
                            assert_public_page(await page.content(),ValueError)
                            if await button.count() and await button.first.is_visible():
                                diagnostic['keyboard_activation']=True
                                await button.first.press('Enter',timeout=4000)
                                try:
                                    await page.locator(VK_INFO).wait_for(state='visible',timeout=8000)
                                    result['expanded']=True
                                except BrowserTimeout:pass
                    if content_stop['status'] is not None:raise ValueError('PublicContent'+str(content_stop['status']))
                    try:
                        await wait_vk_public_content(page)
                    except BrowserTimeout:
                        result['render_diagnostic']='public_sections_timeout'
                    # The modal can finish loading during the existing public-
                    # content wait. Do not preserve a stale first-wait timeout.
                    diagnostic['modal_visible']=bool(await page.locator(VK_INFO).count() and await page.locator(VK_INFO).first.is_visible())
                    if diagnostic['modal_visible']:result['expanded']=True
                    diagnostic['modal_url_present']=bool(parse_qs(urlsplit(page.url).query).get('w'))
                    # Contacts header opens the full contacts list, not an
                    # arbitrary next/More button or a person profile.
                    phase='export'
                    first_url=page.url
                    first_html=scoped_public_html(await page.content())
                    contact_section=page.locator('[data-testid="community-info-contacts"]')
                    result['contacts_expected']=0
                    if await contact_section.count():
                        header=contact_section.locator('[data-testid="community-info-contacts-header"], [data-testid="community-info-header"]')
                        if await header.count():
                            text=await header.first.inner_text()
                            number=re.search(r'Контакты\s*(\d+)',text)
                            result['contacts_expected']=int(number.group(1)) if number else 0
                            await header.first.click(timeout=4000)
                            try:
                                await page.locator('[role="dialog"][aria-label="Контакты"], [data-testid="community-contacts-modal"], [data-testid="group-contacts-modal"]').first.wait_for(state='visible',timeout=8000)
                            except BrowserTimeout: pass
                    # Explicit contacts modal may virtualize; exhaust bounded
                    # scroll region and collect each rendered contact row.
                    snapshots=[first_html]
                    for _ in range(12):
                        snapshot=await page.content()
                        scoped=scoped_public_html(snapshot)
                        if scoped in snapshots: break
                        snapshots.append(scoped)
                        moved=await page.evaluate('''() => {const box=document.querySelector('[role="dialog"][aria-label="Контакты"], [data-testid="community-contacts-modal"], [data-testid="group-contacts-modal"]'); if(!box)return false; const candidates=[box,...box.querySelectorAll('*')].filter(e=>e.scrollHeight>e.clientHeight+10&&e.clientHeight>60); let moved=false;for(const e of candidates){const old=e.scrollTop;e.scrollTop=e.scrollHeight;moved=moved||old!==e.scrollTop;}return moved;}''')
                        if not moved: break
                        await page.wait_for_timeout(350)
                    final_url=page.url
                    base=final_url.split('?',1)[0].split('#',1)[0]
                    if canonical_url(base)!=url: raise ValueError('Unexpected identity redirect')
                    html=''.join(snapshots)
                    # Actual numeric community identity in VK's own expanded
                    # modal URL supplies conservative vanity-to-community proof.
                    w=parse_qs(urlsplit(first_url).query).get('w',[''])[0]
                    full_soup=BeautifulSoup(html,'html.parser')
                    modal=full_soup.select_one('[role="dialog"][aria-label="Контакты"]')
                    result['contacts_collected']=len({str(row) for row in full_soup.select('[role="dialog"][aria-label="Контакты"] [role="listitem"]')})
                    result['contacts_complete']=not result['contacts_expected'] or bool(modal and result['contacts_collected']>=result['contacts_expected'])
                    if result['expanded'] and re.fullmatch(r'club[1-9][0-9]*',w):
                        html += '<link rel="canonical" href="https://vk.com/'+w+'">'
                    assert_public_page(await page.content(), ValueError)
                    if content_stop['status'] is not None:raise ValueError('PublicContent'+str(content_stop['status']))
                    complete_readable=any(n.get_text(' ',strip=True) for n in full_soup.select(VK_PUBLIC))
                    inline_readable=bool(full_soup.select_one('[data-testid="group-info-more-info"]')) and any(n.get_text(' ',strip=True) for n in full_soup.select(VK_INLINE))
                    readable=complete_readable or inline_readable
                    expansion_complete=result['expanded'] or not await button.count()
                    if not expansion_complete:
                        # No modal read: zero observed contacts is not proof
                        # that the community has none.
                        result['contacts_complete']=None
                    if not readable:
                        result['error']='NoReadablePublicSections'
                    elif not expansion_complete or not complete_readable:
                        result['error']='PublicExpansionIncomplete'
                    result.update(html=html,status=('checked' if result['contacts_complete'] and expansion_complete and complete_readable else 'partial') if readable else 'unavailable',contacts_sections=html.count('community-info-contacts'),contacts_modal=bool(modal))
                except Exception as exc:
                    result.update(status='unavailable',error=_safe_render_failure(exc,phase))
                finally:
                    await page.close()
                cache.put(url,result)
                results[url]=result
                if progress: progress(url,result)
        try: await asyncio.gather(*(one(u) for u in validated))
        finally: await context.close(); await browser.close()
    return results
