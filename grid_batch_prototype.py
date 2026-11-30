"""Isolated offline map-grid experiment. No default Reader/service modifications.

The grid is a bounded planning geometry, NOT proof of administrative coverage.
Only observed public search URLs can enter Reader; no private API or guessed
bbox/spn search URL is generated. The existing Reader owns all queues/fairness,
filters, historical dedup, source blocking, metric verification and checkpoints.
"""
import math
from urllib.parse import urlparse, urljoin, parse_qs
from discovery_links import _Links

class CoverageGap(RuntimeError):
    """Missing captured evidence; must never turn into a successful empty page."""


def observed_grid_links(text, source_url):
    """Only actual public same-search anchors; static-map ll/spn is not search proof."""
    base=urlparse(source_url)
    if base.scheme!='https' or base.netloc!='yandex.ru' or '/maps/' not in base.path or '/search/' not in base.path:
        raise ValueError('public Yandex search source required')
    parser=_Links(); parser.feed(text); parser.close(); found=[]
    for attrs,label in parser.links:
        target=urljoin(source_url,attrs.get('href','')); u=urlparse(target)
        if u.scheme!='https' or u.netloc!=base.netloc or u.path!=base.path or u.fragment:continue
        query=parse_qs(u.query)
        if set(query)-{'ll','spn','bbox','z','page'}:continue
        try:
            if 'bbox' in query:
                vals=query['bbox'][0].replace('~',',').split(',')
                bounds=tuple(map(float,vals))
                plan_grid(bounds,rows=1,columns=1)
            elif 'll' in query and 'spn' in query:
                x,y=map(float,query['ll'][0].split(',')); dx,dy=map(float,query['spn'][0].split(','))
                plan_grid((x-dx/2,y-dy/2,x+dx/2,y+dy/2),rows=1,columns=1)
            else:continue
        except (ValueError,TypeError):continue
        if target not in found:found.append(target)
        if len(found)==64:break
    return found


def require_grid_links(text,source_url):
    links=observed_grid_links(text,source_url)
    if not links:raise CoverageGap('No observed supported public grid search anchors: '+source_url)
    return links


def initial_checkpoint(settings, frontier):
    """Opt-in private Reader seam; caller supplies observed URL provenance.

    No second queue/scheduler: Reader retains capacity128, persisted overflow,
    four-slot producer fairness and oldest-unknown aging. No cache is fabricated.
    """
    from maps_reader import validate_settings,effective_queries
    from search_checkpoint import seal_checkpoint,validate_checkpoint
    s=validate_settings(settings)
    if not (s['finish_target'] and s['ranges_mode'] and s['until_target']):
        raise ValueError('requires modern finish-target Reader')
    unique=[]; seen=set()
    if len(frontier)>64:raise ValueError('frontier capped at64')
    for url,seed,niche in frontier:
        u=urlparse(url)
        if u.scheme!='https' or u.netloc!='yandex.ru' or not u.path.startswith('/maps/') or '/search/' not in u.path:
            raise ValueError('public search URL required')
        if niche not in effective_queries(s):raise ValueError('niche mismatch')
        if url not in seen:unique.append([url,seed,niche]);seen.add(url)
    if not unique:raise ValueError('empty observed frontier')
    state=dict(phase='collecting',frontier=unique,frontier_initialized=True)
    for key in ('pendingcandidates','acceptedresults','discovery','harvested','usedseeds','fingerprints','seenorg','acceptedchains','reviewed_ids','enriched','public_queries','rejected_samples'):state[key]=[]
    for key in ('observations','progress','metricscache','sourcecache','network_sources','chain_cache','rejection_counts'):state[key]={}
    state['queuedURLs']=sorted(seen)
    state['query_categories']={n:[] for n in effective_queries(s)}
    return validate_checkpoint(seal_checkpoint(s,state),s)


class CapturedHTTP:
    """Exact local evidence only. Never has a network fallback."""
    def __init__(self,directory,*,max_calls=24):
        import json
        from pathlib import Path
        self.entries={};self.calls=[];self.max_calls=max_calls
        for path in sorted(Path(directory).glob('*.json')):
            meta=json.loads(path.read_text(encoding='utf-8'))
            if 'url' in meta:self.entries[meta['url']]=(meta,path.with_suffix('.html'))
    def get(self,url):
        import maps_reader as m
        if len(self.calls)>=self.max_calls:raise CoverageGap('Offline HTTP budget reached before '+url)
        if url not in self.entries:raise CoverageGap('Uncaptured URL: '+url)
        meta,path=self.entries[url]
        if not path.is_file():raise CoverageGap('Missing body: '+str(path))
        self.calls.append(url)
        if meta.get('http_status') in (429,403):raise m.p.Blocked('Captured HTTP '+str(meta['http_status']))
        if meta.get('http_status')!=200 or meta.get('curl_exit',0):raise m.p.Unavailable('Captured source failure '+str(meta.get('http_status')))
        return path.read_text(encoding='utf-8',errors='replace')


def plan_grid(bounds, *, rows=2, columns=2):
    """Non-overlapping interiors; shared edges. Moscow-area safety envelope only.

    Explicit extent required; the envelope is not an administrative boundary.
    Actual eligibility must additionally use Reader's Moscow/address scope.
    """
    if (type(rows) is not int or type(columns) is not int
            or rows<1 or columns<1 or rows*columns>64):
        raise ValueError('grid must contain 1..64 cells')
    if len(bounds)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in bounds):
        raise ValueError('finite west,south,east,north required')
    w,s,e,n=bounds
    if not (35<=w<e<=41 and 54<=s<n<=57):
        raise ValueError('outside Moscow-area safety envelope or inverted extent')
    xs=[w+(e-w)*i/columns for i in range(columns)]+[e]
    ys=[s+(n-s)*i/rows for i in range(rows)]+[n]
    return [(xs[x],ys[y],xs[x+1],ys[y+1]) for y in range(rows) for x in range(columns)]
