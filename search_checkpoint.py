"""Private, JSON-only Reader continuation. Never accept this from a client.

Integrity checksum detects storage corruption, not malicious edits. Settings bind
business gates and versioned contact policies; retired legacy optional flags and
the finish_target migration retain their exact historical fingerprint.
No HTML, credentials, or network calls are stored/performed here.
"""
import copy
import hashlib
import json
from pathlib import Path

OPTIONAL={'finish_target','phone_required','telegram_required','whatsapp_required','email_required','site_enabled','site_mode'}
def _digest(value):
 return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def settings_fingerprint(settings):
 from maps_reader import validate_settings,effective_queries
 s=validate_settings(settings)
 # Preserve the exact legacy hash; new explicit policies bind every gate.
 excluded=OPTIONAL|{'contact_filters_version','vk_required','message_match','telegram_channel_required','vk_community_required'}
 value={k:v for k,v in s.items() if k not in excluded and k!='telegram_bot_required'}
 # Additive false must not change any historical v0/v1/v2 checksum.
 if s['telegram_bot_required']:value['telegram_bot_required']=True
 if s.get('queries')==[]:value['category_search_policy']='unrestricted_organizations_v1'
 if s['contact_filters_version']>=1:
  policy=excluded-{'finish_target'}
  if s['contact_filters_version']==1:policy=policy-{'telegram_channel_required','vk_community_required'}
  value['public_contact_policy']={k:s[k] for k in sorted(policy)}
 return _digest(value)
def saved_settings_match(saved, current):
 # Only the additive false defaults may be absent in historical provider
 # snapshots. All other values retain exact comparison, including version.
 if not isinstance(saved,dict):return False
 upgraded=dict(telegram_channel_required=False,vk_community_required=False,telegram_bot_required=False)
 upgraded.update(saved)
 return upgraded==current

def seal_checkpoint(settings, state):
 # The private contract is JSON-only. Serialize once for integrity and detach
 # with the C JSON decoder instead of walking the large graph in Python, then
 # serializing that same graph again to compute its digest.
 value=dict(state,version=1,settingsfingerprint=settings_fingerprint(settings))
 encoded=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
 value=json.loads(encoded)
 value['checksum']=hashlib.sha256(encoded).hexdigest()
 return value
def validate_checkpoint(value,settings):
 try:
  if not isinstance(value,dict) or value.get('version')!=1:raise ValueError('checkpoint version')
  data=copy.deepcopy(value); checksum=data.pop('checksum')
  if checksum!=_digest(data) or data['settingsfingerprint']!=settings_fingerprint(settings):raise ValueError('checkpoint binding/integrity')
  if data['phase'] not in ('collecting','preparing','finished'):raise ValueError('checkpoint phase')
  for key in ('frontier','pendingcandidates','acceptedresults','discovery','harvested'):
   if not isinstance(data[key],list):raise ValueError('checkpoint '+key)
  for key in ('observations','progress','metricscache','sourcecache','network_sources','chain_cache','query_categories','rejection_counts'):
   if not isinstance(data[key],dict):raise ValueError('checkpoint '+key)
  for key in ('queuedURLs','usedseeds','fingerprints','seenorg','acceptedchains','reviewed_ids','enriched','public_queries','rejected_samples'):
   if not isinstance(data[key],list):raise ValueError('checkpoint '+key)
  from maps_reader import safe_link
  for item in data['frontier']:
   if len(item)!=3 or not safe_link(item[0]) or not isinstance(item[2],str):raise ValueError('checkpoint frontier')
  keys=[r['key'] for r in data['acceptedresults']]
  if len(keys)!=len(set(keys)) or len(keys)>settings['limit']:raise ValueError('checkpoint accepted')
  if any(not isinstance(r,dict) or not str(r.get('id','')).isdigit() for r in data['pendingcandidates']):raise ValueError('checkpoint candidates')
  # Optional additions preserve old private checkpoints without rewriting them.
  if 'candidate_tail' in data:
   tail=data['candidate_tail']
   if not isinstance(tail,list) or any(not isinstance(r,dict) or not isinstance(r.get('id'),str) or not r['id'].isdigit() for r in tail):raise ValueError('checkpoint tail')
  if 'cooperative_queue' in data:
   q=data['cooperative_queue']
   if not isinstance(q,dict) or set(q)!={'slots','picks'} or any(type(q[k]) is not int or q[k]<0 for k in q):raise ValueError('checkpoint coordinator')
  if 'contact_documents' in data:
   docs=data['contact_documents']
   if not isinstance(docs,dict):raise ValueError('checkpoint contact documents')
   for url,doc in docs.items():
    if not safe_link(url) or not isinstance(doc,dict) or not isinstance(doc.get('found'),dict) or not isinstance(doc.get('social'),dict) or not isinstance(doc.get('anchors'),list):raise ValueError('checkpoint contact document')
  return copy.deepcopy(value)
 except (KeyError,TypeError,OverflowError,ValueError) as exc:
  raise ValueError('Invalid or incompatible Reader checkpoint') from exc

def bootstrap_reader_resume(job,evidence_dir):
 """Rebuild a legacy continuation using only persisted, actually observed pages.

Discovery reports supply original niche association. HTTP metadata establishes
visited URLs; pagination uses actual anchors, street seeds observed addresses.
The original accepted snapshots are copied intact, never rewritten in the job.
"""
 from maps_reader import validate_settings,parse_businesses,p,effective_queries
 from discovery_links import observed_pagination
 from urllib.parse import quote
 s=validate_settings(job['settings'])
 if job.get('checkpoint') is not None:
  cp=validate_checkpoint(job['checkpoint'],s)
  original=copy.deepcopy(job.get('results',cp['acceptedresults']))
  keys={r['key'] for r in original}
  if len(keys)!=len(original) or not {r['key'] for r in cp['acceptedresults']}<=keys or len(keys)>s['limit']:raise ValueError('Stored accepted snapshots disagree with checkpoint')
  # The trusted job store may have newer registration/contact checks than the
  # last Reader checkpoint. Preserve those complete snapshots, never roll back.
  cp['acceptedresults']=original
  cp['seenorg']=sorted(set(cp['seenorg'])|keys)
  cp['acceptedchains']=sorted(set(cp['acceptedchains'])|{str(r['chain_id']) for r in original if r.get('chain_id')})
  cp['pendingcandidates']=[r for r in cp['pendingcandidates'] if 'org:'+r['id'] not in keys]
  cp.pop('checksum',None)
  return seal_checkpoint(s,cp)
 if not (s['ranges_mode'] and s['until_target']):raise ValueError('Only modern jobs can resume')
 reports=copy.deepcopy(job.get('summary',{}).get('discovery',[]))
 if not reports:raise ValueError('No observed discovery evidence to resume')
 accepted=copy.deepcopy(job.get('results',[])); observations={}; sourcecache={}; visited=set(); metadata={}; processed_ids=set()
 directory=Path(evidence_dir)
 for path in directory.glob('*.json'):
  try:
   meta=json.loads(path.read_text(encoding='utf-8')); url=meta['url']
   if isinstance(url,str):metadata[url]=(meta,path.with_suffix('.html'))
  except (ValueError,KeyError,OSError):continue
 frontier=[]; queued=set(); seeds=set(); fingerprints=[]; categories={n:set() for n in effective_queries(s)}
 roots=[]
 for report in reports:
  url=report['url']; niche=report.get('query_niche',s['query']); queued.add(url)
  if '/search/' in url:roots.append(url.split('/search/',1)[0]+'/')
  if url not in metadata:raise ValueError('Missing HTTP evidence for discovery '+url)
  meta,path=metadata[url]
  if meta.get('http_status')!=200 or meta.get('curl_exit',0)!=0:
   frontier.append([url,report.get('seed'),niche]);continue
  text=path.read_text(encoding='utf-8',errors='replace')
  try:rows=parse_businesses(text,include_promoted=True,include_geography=s['smart_search'])
  except p.Unavailable:
   frontier.append([url,report.get('seed'),niche]);continue
  visited.add(url); checked=report.get('checked_at') or meta.get('checked_at')
  links=observed_pagination(text,url)
  sourcecache[url]=dict(rows=rows,pagination=links)
  if report.get('status') in ('parsed','repeated_page'):processed_ids.update(r['id'] for r in rows)
  fingerprints.append([niche,sorted(r['id'] for r in rows)])
  for target in links:
   frontier.append([target,dict(strategy='observed_pagination',source_url=url,checked_at=checked,depth=(report.get('seed') or {}).get('depth',0)+1),niche])
  for r in rows:
   categories.setdefault(niche,set()).update(p.norm(v.get('name','') if isinstance(v,dict) else v) for v in r.get('categories',[]))
   observations.setdefault(r['id'],r|dict(source_url=url,checked_at=checked,query_niche=niche))
   if not p.in_city(r['address'],s['city']):continue
   parts=[v.strip() for v in r['address'].split(',')]
   index=next((i for i,v in enumerate(parts) if p.norm(v)==p.norm(s['city'])),None)
   if index is None or len(parts[index+1:])<2:continue
   refinement=parts[index+1]
   import re
   if not 3<=len(refinement)<=100 or not re.fullmatch(r"[\w .()№’'\-]+",refinement) or not any(c.isalpha() for c in refinement):continue
   seeds.add((niche,p.norm(refinement)))
   target=url.split('/search/',1)[0]+'/search/'+quote((niche or 'организации')+' '+s['city']+' '+refinement,safe='')+'/'
   frontier.append([target,dict(org_id=r['id'],address=r['address'],refinement=refinement,source_url=url,checked_at=checked),niche])
 # Reuse successful network-search/detail evidence as well as discovery pages.
 # Only reported discovery pages create a frontier/niche; never invent that
 # association for unrelated HTTP records.
 network_sources={}; metricscache={}
 from rating_verification import detail_metrics
 for url,(meta,path) in metadata.items():
  if url in visited or meta.get('http_status')!=200 or meta.get('curl_exit',0)!=0:continue
  if not url.startswith('https://yandex.ru/maps/'):continue
  try:
   text=path.read_text(encoding='utf-8',errors='replace')
   if '/search/' in url:
    network_sources[url]=parse_businesses(text,include_promoted=True)
   elif '/org/' in url:
    import re
    match=re.search(r'/org/(?:[^/]+/)?([0-9]+)(?:/|$)',url)
    if match:
     metricscache[match[1]]=detail_metrics(p.objects(text),match[1])|dict(url=url,checked_at=meta.get('checked_at'))
  except (OSError,ValueError,p.Unavailable):continue
 unique=[]
 for item in frontier:
  if item[0] in visited or any(x[0]==item[0] for x in unique):continue
  unique.append(item);queued.add(item[0])
 acceptedkeys={r['key'] for r in accepted}
 progress=copy.deepcopy(job.get('progress',{}))
 rejection_counts=copy.deepcopy(job.get('summary',{}).get('rejection_counts',{}))
 rejected_samples=copy.deepcopy(job.get('summary',{}).get('rejected_samples',[]))
 # A terminal requesting-page report plus matching unique-ID/count evidence
 # proves earlier parsed batches completed. Keep their counters and do not
 # re-reject the same thousands of IDs. Ambiguous mid-batch stops are re-audited.
 complete=(len(processed_ids)==progress.get('reviewed') and
           progress.get('rejected',0)+len(accepted)==len(processed_ids) and
           {key.removeprefix('org:') for key in acceptedkeys}<=processed_ids)
 if complete:
  seenkeys=acceptedkeys|{'org:'+oid for oid in processed_ids}; reviewed_ids=processed_ids
 else:
  seenkeys=acceptedkeys;reviewed_ids={key.removeprefix('org:') for key in acceptedkeys}
  progress['legacy_reaudit_reviewed_before']=progress.get('reviewed',0)
  progress['rejected']=0;progress['reviewed']=len(reviewed_ids)
  rejection_counts={};rejected_samples=[]
 pending=[r for r in observations.values() if 'org:'+r['id'] not in seenkeys]
 state=dict(phase='collecting',frontier=unique,frontier_initialized=True,pendingcandidates=pending,queuedURLs=sorted(queued),usedseeds=[list(x) for x in seeds],fingerprints=fingerprints,seenorg=sorted(seenkeys),acceptedchains=sorted({str(r['chain_id']) for r in accepted if r.get('chain_id')}),observations=observations,harvested=[],metricscache=metricscache,sourcecache=sourcecache,acceptedresults=accepted,discovery=reports,progress=progress,rejection_counts=rejection_counts,rejected_samples=rejected_samples,reviewed_ids=sorted(reviewed_ids),enriched=[],public_queries=sorted(visited),network_sources=network_sources,chain_cache={},query_categories={k:sorted(v) for k,v in categories.items()})
 return seal_checkpoint(s,state)
