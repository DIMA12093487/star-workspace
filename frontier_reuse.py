"""Optional server-only NEW-search URL continuation; never a response cache.

A donor's observed anchors are a scheduling hint, not qualification evidence.
Only a complete matching most-recent job is considered. Invalid hints go cold;
ordinary same-job resume still uses the original fail-closed validator.
"""
import copy
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse, unquote

TTL_SECONDS=3600

def _time(value):
 value=datetime.fromisoformat(value.replace('Z','+00:00'))
 if value.tzinfo is None:raise ValueError('missing timezone')
 return value

def _binding(settings):
 from maps_reader import validate_settings
 return {k:v for k,v in validate_settings(settings).items() if k!='limit'}

def plan_frontier(settings,jobs,load_checkpoint,*,now=None):
 """Return (sealed private fresh checkpoint or None, public diagnostic).

Caller provides trusted Store jobs/checkpoints, never HTTP donor selection.
No donor is mutated. No requests, HTTP bodies or candidate rows are reused.
"""
 import maps_reader as m
 from search_checkpoint import validate_checkpoint,seal_checkpoint
 from discovery_links import observed_pagination
 s=m.validate_settings(settings); now=now or datetime.now(timezone.utc)
 def cold(reason):return None,dict(enabled=False,strategy='cold_roots',reason=reason)
 if not (s['finish_target'] and s['ranges_mode'] and s['until_target']):return cold('not_applicable')
 matching=[]
 for job in jobs:
  try:
   if _binding(job['settings'])==_binding(s):matching.append(job)
  except (ValueError,KeyError,TypeError):continue
 if not matching:return cold('no_matching_donor')
 donor=max(matching,key=lambda j:j['created_at'])
 try:
  if donor['status']!='completed' or donor['summary'].get('reason')!='limit_reached':return cold('latest_matching_not_complete')
  if len(donor['results'])!=donor['settings']['limit']:return cold('donor_count_incomplete')
  cp=validate_checkpoint(load_checkpoint(donor['id']),donor['settings'])
  if {r['key'] for r in cp['acceptedresults']}!={r['key'] for r in donor['results']}:return cold('donor_count_incomplete')
  context=cp.get('fresh_context',{})
  was_warm=cp.get('warm_frontier') or donor['summary'].get('discovery_reuse',{}).get('enabled')
  if was_warm and not context.get('started_at'):return cold('missing_warm_context')
  started=context.get('started_at',donor['created_at']);age=(now-_time(started)).total_seconds()
  if not 0<=age<TTL_SECONDS:return cold('context_expired')
  if not _time(donor['created_at'])<=_time(donor['finished_at'])<=now:return cold('invalid_donor_clock')
  roots={'Москва':'https://yandex.ru/maps/213/moscow/','Санкт-Петербург':'https://yandex.ru/maps/2/saint-petersburg/'}
  root=roots.get(s['city'])
  if not root:return cold('unsupported_geography')
  niches=m.effective_queries(s);sources=m.discovery_sources(root,niches,s['city'],s['include_moscow_region'])
  reports={r['url']:r for r in cp['discovery'] if r.get('status') in ('parsed','repeated_page')}
  covered=set(context.get('root_urls',[]))|set(reports)
  root_urls=[x[0] for x in sources]
  if not set(root_urls)<=covered:return cold('incomplete_fresh_root_context')
  def in_scope(url,niche):
   if not m.safe_link(url):return False
   u=urlparse(url)
   if u.scheme!='https' or u.netloc!='yandex.ru' or u.fragment:return False
   prefixes=[unquote(x[0])[:-1] for x in sources if x[2]==niche]
   path=unquote(u.scheme+'://'+u.netloc+u.path)
   return any(path==prefix+'/' or path.startswith(prefix+' ') for prefix in prefixes)
  frontier=[];unique=set();proofs=[]
  inherited={(x['url'],x['source_url'],x['query_niche']) for x in context.get('observed_anchors',[])}
  for item in cp['frontier']:
   url,seed,niche=item
   if not isinstance(seed,dict) or seed.get('strategy')!='observed_pagination' or niche not in niches:continue
   parent=seed.get('source_url');report=reports.get(parent)
   inherited_proof=(url,parent,niche) in inherited
   if not (inherited_proof or report and report.get('query_niche')==niche):continue
   if not in_scope(parent,niche) or not in_scope(url,niche):continue
   if url in cp['sourcecache'] or url in reports or url in unique:continue
   observed=cp['sourcecache'].get(parent,{}).get('pagination',[])
   # Re-run the restrictive anchor URL validator, without using any HTTP body.
   anchor='<a href="'+escape(url,quote=True)+'" rel="next">next</a>'
   if not (inherited_proof or url in observed) or url not in observed_pagination(anchor,parent):continue
   frontier.append(copy.deepcopy(item));unique.add(url)
   proofs.append(dict(url=url,source_url=parent,query_niche=niche))
  if not frontier:return cold('no_unvisited_observed_anchors')
  # One scheduling hint from completed PAST observations only. No row or
  # negative identity enters the new qualification state or later scheduler.
  from collections import Counter
  pages=Counter(r['query_niche'] for r in reports.values());yields=Counter()
  for record in donor['results']:
   evidence=record.get('evidence',[]);report=reports.get(evidence[0].get('url')) if evidence else None
   if report:yields[report['query_niche']]+=1
  first=max(range(len(frontier)),key=lambda i:(yields[frontier[i][2]]/max(1,pages[frontier[i][2]]),-i))
  frontier.insert(0,frontier.pop(first))
  # Explicit fresh rechecks, after continuation pagination, not first 36 again.
  frontier.extend([[url,dict(strategy='fresh_recheck_fallback'),niche] for url,_,niche in sources])
  state=dict(phase='collecting',frontier=frontier,frontier_initialized=True,
    # Never suppress discarded, unvisited refinements. Fresh pages may observe
    # them again; only actually visited URLs and the retained frontier are queued.
    pendingcandidates=[],queuedURLs=sorted(set(cp['sourcecache'])|set(reports)|unique|set(root_urls)),usedseeds=[],
    fingerprints=[],seenorg=[],acceptedchains=[],observations={},harvested=[],metricscache={},sourcecache={},
    acceptedresults=[],discovery=[],progress={},rejection_counts={},rejected_samples=[],reviewed_ids=[],enriched=[],
    public_queries=[],network_sources={},chain_cache={},query_categories={},
    fresh_context=dict(started_at=started,root_urls=root_urls,observed_anchors=proofs),warm_frontier=True)
  info=dict(enabled=True,strategy='fresh_observed_pagination_then_root_recheck',donor_job_id=donor['id'],
    context_started_at=started,context_age_seconds=round(age,3),ttl_seconds=TTL_SECONDS,
    observed_frontier_count=len(unique),fallback_root_count=len(root_urls),covered_niche_count=len(niches),
    donor_completed_count=len(donor['results']),copied_results=0,copied_http_responses=0)
  return seal_checkpoint(s,state),info
 except (ValueError,TypeError,KeyError,AttributeError,OverflowError):return cold('invalid_optional_donor')
