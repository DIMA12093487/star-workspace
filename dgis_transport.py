"""Owned public 2GIS browser transport. Importing never launches a browser.

Use a dedicated profile_dir, not an existing personal Chrome profile. Construct,
call and close on one worker thread. Website HTTP is deliberately separate.
Only observed card markup/links are used; no private API or application state.
"""
import json
import re
import threading
import time
import sys
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs

import dgis_reader as d

SNAPSHOT = """() => {
 const c = document.querySelector('._8hh56jx');
 const anchors = document.querySelectorAll('a[href]');
 // Fail closed at the observation bound; never call a truncated frame complete.
 if (anchors.length > 10000) throw new Error('2GIS anchor snapshot bound');
 const clone = document.documentElement.cloneNode(true);
 const copies = clone.querySelectorAll('a[href]');
 anchors.forEach((a, i) => {
   let visible = Array.from(a.getClientRects()).some(r => r.width > 0 && r.height > 0);
   if (typeof a.checkVisibility === 'function')
     visible = visible && a.checkVisibility({checkOpacity:true, checkVisibilityCSS:true, contentVisibilityAuto:true});
   for (let n = a; n && visible; n = n.parentElement) {
     const s = getComputedStyle(n);
     if (n.hidden || n.getAttribute('aria-hidden') === 'true' || s.display === 'none' ||
         s.visibility === 'hidden' || s.visibility === 'collapse' || Number(s.opacity) === 0 ||
         s.contentVisibility === 'hidden') visible = false;
   }
   // Stamp the clone, not the service-owned live DOM. The attribute survives
   // soup parsing and detached-anchor serialization in virtual search frames.
   if (!visible) copies[i].setAttribute('hidden', '');
 });
 return {html: clone.outerHTML, container: !!c,
 top:c?.scrollTop, height:c?.clientHeight, total:c?.scrollHeight};
}"""
SCROLL = """() => {const c=document.querySelector('._8hh56jx');
 if(c) c.scrollTop = Math.min(c.scrollHeight, c.scrollTop + Math.max(1,c.clientHeight*0.8));}"""
RESET = """() => {const c=document.querySelector('._8hh56jx'); if(c) c.scrollTop = 0;}"""


def public_url_allowed(url):
    if d.catalog_url_allowed(url): return True
    if not isinstance(url, str) or not d.m.safe_link(url): return False
    u = urlparse(url)
    if u.scheme != 'https' or u.netloc != '2gis.ru' or u.fragment or u.params or ';' in url.split('?', 1)[0]: return False
    if '/rubricId/' in u.path and u.query:
        # Keep new-route page spelling canonical; parse_qs alone silently
        # discards empty fields and decodes disguised keys/integers.
        for field in u.query.split('&'):
            if not re.fullmatch(r'(?:page=[1-9][0-9]*|(?:m|immersive)=[^&]+)', field): return False
    query=parse_qs(u.query,keep_blank_values=True)
    if set(query)-{'page','m','immersive'} or any(len(v)!=1 for v in query.values()):return False
    if 'page' in query and not re.fullmatch(r'[1-9][0-9]*',query['page'][0]):return False
    # The public app adds this rendering toggle after navigation. It changes
    # neither the search term nor browser identity/protection mechanisms.
    if 'immersive' in query and query['immersive'][0] not in ('on','off','0','1','true','false'):return False
    if 'm' in query:
        viewport=re.fullmatch(r'(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)',query['m'][0])
        if not viewport:return False
        longitude,latitude,zoom=map(float,viewport.groups())
        if not (-180<=longitude<=180 and -90<=latitude<=90 and 0<=zoom<=30):return False
    # A catalogue may acquire the same bounded rendering toggles as search.
    # Keep its canonical discovery URLs strict; never allow catalogue paging.
    if d.catalog_url_allowed(u._replace(query='').geturl()):
        return 'page' not in query
    if re.fullmatch(r'/moscow/firm/[0-9]+', u.path):
        return 'page' not in query
    return d._search_base(u.path) is not None


def same_public_document(requested, final):
    """Rendering toggles may vary; path and effective page must not.

    Absent page means page 1 (or the explicit /page/N route). Only the
    existing public_url_allowed query/value bounds apply, never arbitrary keys.
    """
    if not public_url_allowed(requested) or not public_url_allowed(final): return False
    def identity(url):
        u = urlparse(url)
        path_page = re.search(r'/page/([1-9][0-9]*)$', u.path)
        default = path_page[1] if path_page else '1'
        page = parse_qs(u.query).get('page', [default])[0]
        if path_page and page != default: return None
        return (u.path, page)
    a, b = identity(requested), identity(final)
    return a is not None and a == b


class PublicBrowserTransport:
    def __init__(self, *, profile_dir, evidence_dir, cancel=None, timeout_ms=30000,
                 pace_seconds=1.0, settle_ms=350, max_scroll_steps=80,
                 headless=True, channel='chrome', playwright_factory=None, hide_owned_window=False):
        if not profile_dir or not evidence_dir: raise ValueError('Dedicated profile_dir and evidence_dir required')
        if type(hide_owned_window) is not bool: raise ValueError('Invalid hidden window mode')
        if hide_owned_window and (headless is not False or channel != 'chrome'):
            raise ValueError('Hidden collection requires headed owned Chrome')
        if timeout_ms <= 0 or pace_seconds < 0 or settle_ms < 0 or max_scroll_steps < 1:
            raise ValueError('Invalid transport bounds')
        self.profile_dir = Path(profile_dir).resolve()
        self.evidence_dir = Path(evidence_dir).resolve()
        self.cancel = cancel if cancel is not None else threading.Event()
        self.timeout_ms = timeout_ms; self.pace_seconds = pace_seconds
        self.settle_ms = settle_ms; self.max_scroll_steps = max_scroll_steps
        self.headless = headless; self.channel = channel; self.factory = playwright_factory
        self.hide_owned_window = hide_owned_window
        self._window_native = None; self._window_owner = None
        self._owner = None; self._pw = None; self._context = None; self._page = None
        self._closed = False; self._blocked = False; self._last = 0; self._serial = 0

    def _thread(self):
        ident = threading.get_ident()
        if self._owner is None: self._owner = ident
        if self._owner != ident: raise RuntimeError('2GIS transport must stay on its owning thread')

    def _check(self):
        if self._blocked: raise d.m.p.Blocked('2GIS block latch; manual intervention required')
        if self.cancel.is_set(): raise d.m.p.Stopped('cancelled')
        if self._closed: raise d.m.p.Unavailable('2GIS transport is closed')
        if self._context is not None: self._hide_collection_window()

    def _hide_collection_window(self):
        if self.hide_owned_window:
            try:
                self._window_owner = self._window_native.hide_owned_windows(self.profile_dir, self._window_owner)
            except Exception:
                # Never continue collecting with an unverified/visible root.
                self.close()
                raise

    def _wait(self, seconds):
        if seconds > 0 and self.cancel.wait(seconds): raise d.m.p.Stopped('cancelled')
        self._check()

    def _open(self):
        if self._context is not None: return
        if self.factory is None:
            from playwright.sync_api import sync_playwright
            factory = sync_playwright
        else: factory = self.factory
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        if self.hide_owned_window:
            from google_maps_native_windows import WindowsNative
            self._window_native = WindowsNative()
            self._window_native.prepare_hidden_collection(self.profile_dir)
        self._pw = factory().start()
        try:
            # Visibility hints only; ordinary headed Chrome and its default
            # identity/protection arguments stay unchanged. OS hide is verified.
            visibility = {'args':['--start-minimized', '--window-position=-32000,-32000']} if self.hide_owned_window else {}
            self._context = self._pw.chromium.launch_persistent_context(
                str(self.profile_dir), channel=self.channel, headless=self.headless,
                viewport={'width':1440, 'height':1000}, timeout=self.timeout_ms, **visibility)
            self._hide_collection_window()
            self._context.set_default_timeout(self.timeout_ms)
            # Only main-frame public navigations are allowed. Public page assets
            # keep normal browser behavior; never call their endpoints ourselves.
            self._context.route('**/*', self._route)
            self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
            self._page.on('response', self._response)
            self._hide_collection_window()
        except Exception:
            self.close()
            raise

    def _route(self, route):
        req = route.request
        if req.is_navigation_request() and req.frame.parent_frame is None and not public_url_allowed(req.url):
            if 'captcha' in urlparse(req.url).netloc.lower(): self._blocked = True
            route.abort()
        else: route.continue_()

    def _response(self, response):
        if response.status not in (403,429):return
        url=response.url;host=urlparse(url).hostname
        if host in ('catalog.api.2gis.com','catalog.api.2gis.ru','captcha.2gis.ru') or public_url_allowed(url):
            self._blocked = True

    def _remaining(self, deadline):
        self._check()
        remaining = int((deadline-time.monotonic())*1000)
        if remaining <= 0: raise TimeoutError('2GIS request deadline')
        return remaining

    def _snapshot(self, deadline):
        self._remaining(deadline)
        state = self._page.evaluate(SNAPSHOT)
        self._check()
        d.document(state['html'])  # CAPTCHA detection before any retries
        if not public_url_allowed(self._page.url):
            if 'captcha' in urlparse(self._page.url).netloc.lower(): raise d.m.p.Blocked('2GIS CAPTCHA redirect')
            raise d.m.p.Unavailable('2GIS unexpected public redirect')
        return state

    def _settle(self, deadline):
        ms = min(self.settle_ms, self._remaining(deadline))
        self._page.wait_for_timeout(ms)
        self._check()

    def _ready(self, url, deadline):
        for _ in range(12):
            self._settle(deadline)
            state = self._snapshot(deadline)
            if (d.catalog_url_allowed(url) or '/rubricId/' in urlparse(url).path or
                    '/rubricId/' in urlparse(self._page.url).path) and not same_public_document(url, self._page.url):
                raise d.m.p.Unavailable('2GIS: unexpected public document redirect')
            if 'Что-то пошло не так' in d.document(state['html']).get_text(' ', strip=True):
                return state
            try:
                if '/search/' in url:
                    if not state.get('container'): raise d.m.p.Unavailable('Unknown search layout')
                    d.parse_search(state['html'])
                elif d.catalog_url_allowed(url): d.parse_catalog(state['html'], url)
                else: d.parse_detail(state['html'], d.firm(url))
                return state
            except d.m.p.Blocked: raise
            except d.m.p.Unavailable: pass
        raise d.m.p.Unavailable('2GIS layout/identity not ready after bounded wait')

    def _search(self, state, deadline):
        if not state.get('container') or not state.get('height'):
            raise d.m.p.Unavailable('2GIS unsupported scroll container')
        cards = {}; pages = {}; complete = False; stable = 0; previous = None
        # Starting at the top is essential with persistent scroll restoration.
        if state.get('top', 0) > 0:
            self._page.evaluate(RESET); self._settle(deadline); state = self._snapshot(deadline)
        for step in range(self.max_scroll_steps):
            self._remaining(deadline)
            if not state.get('container') or not state.get('height'):
                raise d.m.p.Unavailable('2GIS scroll layout disappeared')
            doc = d.document(state['html'])
            for row in d.parse_search(str(doc)):
                anchor = next((a for a in doc.select('a[href]') if (f := d.firm(a['href'])) and f['key'] == row['key'] and '/tab/' not in a['href']), None)
                if anchor is not None:
                    card = anchor.find_parent(class_='_1kf6gff') or anchor
                    cards.setdefault(row['key'], str(card))
            for a in doc.select('a[href]'):
                if not d.anchor_observed_visible(a): continue
                url = d.urljoin(self._page.url, a['href'])
                if public_url_allowed(url) and '/search/' in url: pages[url] = str(a)
            signature = (state['total'], tuple(cards), tuple(pages))
            bottom = state['top'] + state['height'] >= state['total'] - 2
            stable = stable+1 if bottom and signature == previous else 0
            if stable >= 2:
                complete = True; break
            previous = signature
            self._page.evaluate(SCROLL); self._settle(deadline)
            state = self._snapshot(deadline)
        # Return every observed card, not the final virtualized tail. Paging
        # anchors are copied from the actual DOM, never synthesized.
        return dict(html=''.join(cards.values())+''.join(pages.values()), status=200,
                    url=self._page.url, complete=complete)

    def _failure_evidence(self,exc,response):
        # Diagnostics are structured public transport facts, never raw exception
        # strings, signed redirect queries, browser state or account details.
        try:
            chain=[];codes=[];seen=set();current=exc
            while current is not None and id(current) not in seen and len(chain)<6:
                seen.add(id(current));chain.append(type(current).__name__)
                codes.extend(re.findall(r'net::ERR_[A-Z_]+',str(current)))
                current=current.__cause__
            status=getattr(response,'status',None)
            if type(status) is not int:status=None
            location=getattr(self._page,'url','')
            parsed=urlparse(location)
            catalog_shape=d.catalog_url_allowed(parsed._replace(query='',fragment='').geturl())
            allowed=public_url_allowed(location)
            kind='catalog' if catalog_shape and allowed else 'search' if allowed and '/search/' in parsed.path else 'detail' if allowed else 'non_public'
            safe_path=parsed.path if parsed.hostname=='2gis.ru' and re.fullmatch(r'/moscow/(?:search/[^?#]{1,200}|firm/[0-9]+)(?:/)?',parsed.path) else None
            if catalog_shape:safe_path=parsed.path
            loc=dict(host=parsed.hostname,path=safe_path,query_keys=[k for k in parse_qs(parsed.query) if re.fullmatch(r'[A-Za-z_]{1,32}',k)],fragment_present=bool(parsed.fragment))
            report=dict(error_types=chain,browser_codes=sorted(set(codes)),navigation_status=status,blocked=self._blocked,location_kind=kind,location=loc)
            self.evidence_dir.mkdir(parents=True,exist_ok=True)
            (self.evidence_dir/('failure-'+str(time.time_ns())+'.json')).write_text(json.dumps(report,indent=2),encoding='utf8')
        except Exception:pass # Evidence failure must not mask the original stop.

    def get(self, url):
        self._thread(); self._check()
        if not public_url_allowed(url): raise ValueError('2GIS URL outside public whitelist')
        self._wait(max(0, self.pace_seconds-(time.monotonic()-self._last)))
        deadline = time.monotonic()+self.timeout_ms/1000;response=None
        try:
            self._open()
            for attempt in range(2):
                response = self._page.goto(url, wait_until='domcontentloaded', timeout=self._remaining(deadline))
                self._check()
                if response is None: raise d.m.p.Unavailable('2GIS missing navigation response')
                if response.status in (403,429): raise d.m.p.Blocked('2GIS HTTP block')
                if 500 <= response.status <= 599: raise d.RetryableTransport('2GIS transient HTTP failure')
                if response.status != 200: raise d.m.p.Unavailable('2GIS HTTP '+str(response.status))
                state = self._ready(url, deadline)
                visible = d.document(state['html']).get_text(' ', strip=True)
                if 'Что-то пошло не так' not in visible: break
                if attempt: raise d.m.p.Unavailable('2GIS generic public-page failure')
                self._wait(self.pace_seconds)
            catalog_links = []
            if d.catalog_url_allowed(url):
                # Computed visibility is captured by SNAPSHOT. Catalogue
                # scrolling/exhaustion is unverified: complete=True means this
                # bounded frame was processed, NOT an exhaustive catalogue.
                catalog_links = d.parse_catalog(state['html'], url)
                result = dict(html=state['html'], status=200, url=self._page.url, complete=True)
                evidence = []
            elif '/search/' in url:
                result = self._search(state, deadline)
                evidence = d.parse_search(result['html'])
            else:
                seed = d.firm(url)
                row = d.parse_detail(state['html'], seed)
                # The exact control is present in detail-1.html. Scope it to
                # the already identity-validated selected card, never neighbours.
                selected = self._page.locator('h1').locator('xpath=ancestor::*[contains(concat(" ", normalize-space(@class), " "), " _18lzknl ")][1]')
                button = selected.locator('button._1tkj2hw').filter(has_text=re.compile(r'^Показать телефоны$'))
                if button.count() == 1:
                    button.click(timeout=self._remaining(deadline))
                    self._settle(deadline); state = self._snapshot(deadline)
                    row = d.parse_detail(state['html'], seed)
                result = dict(html=state['html'], status=200, url=self._page.url, complete=True)
                evidence = [row]
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            self._serial += 1
            # Store only parsed public observations, never private app scripts,
            # browser cookies or signed redirect payloads.
            path = self.evidence_dir / (str(time.time_ns())+'-'+str(self._serial)+'.json')
            report = dict(url=result['url'], status=200, complete=result['complete'], rows=evidence)
            if d.catalog_url_allowed(url): report.update(catalog_links=catalog_links, coverage='visible_anchor_snapshot_only')
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
            return result
        except d.m.p.Blocked:
            self._blocked = True
            raise
        except (d.m.p.Unavailable, d.m.p.Stopped, TimeoutError, OSError): raise
        except Exception as exc:
            if self._blocked:raise d.m.p.Blocked('2GIS CAPTCHA/access restriction; manual intervention required') from exc
            raise d.m.p.Unavailable('2GIS browser transport: '+type(exc).__name__) from exc
        finally:
            error=sys.exc_info()[1]
            if error is not None:self._failure_evidence(error,response)
            self._last = time.monotonic()

    __call__ = get

    def close(self):
        self._thread()
        if self._closed: return
        self._closed = True
        try:
            if self._context is not None: self._context.close()
        finally:
            if self._pw is not None: self._pw.stop()
            self._context = None; self._page = None; self._pw = None

    def __enter__(self): return self
    def __exit__(self, *args): self.close()
