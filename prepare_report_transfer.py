"""Prepare exact source-row import manifest. Read-only Google and CRM; never apply here."""
import sys,json,hashlib,re,datetime,zipfile,collections
from pathlib import Path
from urllib.request import Request as HTTPRequest,urlopen
from urllib.parse import urlencode
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
sys.path.insert(0,'C:/Users/coolf/repustar-parser-panel');import maps_reader as m
from crm_report_history import SOURCES,MONTHS
BASE=Path('C:/Users/coolf/repustar-parser-panel');SOURCE=BASE/'.private/crm-report-transfer/source-20261017-184601'
def sha(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def norm(x):return re.sub(r'\s+',' ',str(x).casefold()).strip()
with zipfile.ZipFile('C:/Users/coolf/tguserbot/.private/review-audits/20261017-042823/evidence.zip') as z:
 old=json.loads(z.read('evidence/final-results.json'));checked=json.loads(z.read('evidence/snapshot.json'))['captured_at']
audit={(r['report'],r['tab'],norm(r['text']),r['url']):r for r in old}
snapshot=json.loads((SOURCE/'snapshot.json').read_text(encoding='utf-8'));rows=json.loads((SOURCE/'rows.json').read_text(encoding='utf-8'));groups={}
for r in rows:
 book=snapshot['books'][r['report']];sheet=next(s for s in book['sheets'] if s['properties']['title']==r['tab']);month=next((i+1 for i,x in enumerate(MONTHS) if r['tab'].casefold()==x),None)
 if month is None:raise ValueError('Unknown month: '+r['tab'])
 period='2026-'+str(month).zfill(2);sid=book['spreadsheetId'];gid=sheet['properties']['sheetId'];key=(sid,gid,period)
 g=groups.setdefault(key,dict(report_id=sid,tab_id=gid,tab=r['tab'],period=period,captured_at=snapshot['captured_at'],items=[]))
 data=next(d for d in sheet.get('data',[]) if d.get('startRow',0)<r['row']<=d.get('startRow',0)+len(d.get('rowData',[])))
 raw=data['rowData'][r['row']-data.get('startRow',0)-1].get('values',[]);header=next(x['values'] for x in data['rowData'][:12] if 'текст' in [c.get('formattedValue','').strip().casefold() for c in x.get('values',[])])
 heads=[c.get('formattedValue','').strip().casefold() for c in header];di=heads.index('дата') if 'дата' in heads else None;date=raw[di].get('formattedValue','') if di is not None and len(raw)>di else ''
 prior=audit.get((r['report'],r['tab'],norm(r['text']),r['url']));state=prior['status'] if prior else 'unverified'
 if state not in ('visible','hidden','unknown'):state='unverified'
 item=dict(id=sha([sid,gid,r['row'],r['text'],r['url']]),text=r['text'],author=r['author'],address=r['address'],date=date,source_row=r['row'],review_url=r['url'],visibility=state,checked_at=checked if prior else None);g['items'].append(item)
# Novostroy has no separate director report: include only manager rows marked passed.
manager_id=next(s for s,p in SOURCES.items() if p=='Новострой')
class Bounded(Request):
 def __call__(self,*a,**kw):kw['timeout']=15;return super().__call__(*a,**kw)
with m.p.google_dns_guard():
 c=Credentials.from_authorized_user_file(m.p.TOKEN_PATH)
 if not c.valid:c.refresh(Bounded())
 fields='spreadsheetId,sheets(properties(title,sheetId),data(startRow,rowData(values(formattedValue,effectiveValue,hyperlink,textFormatRuns))))'
 u='https://sheets.googleapis.com/v4/spreadsheets/'+manager_id+'?'+urlencode({'ranges':"'Новострой'!A1:Z3000",'includeGridData':'true','fields':fields})
 with urlopen(HTTPRequest(u,headers={'Authorization':'Bearer '+c.token}),timeout=30) as response:manager=json.load(response)
(SOURCE/'novostroy-manager.json').write_text(json.dumps(manager,ensure_ascii=False,indent=2),encoding='utf-8');now=datetime.datetime.now(datetime.timezone.utc).isoformat()
for sheet in manager['sheets']:
 if sheet['properties']['title']!='Новострой':raise ValueError('Unexpected manager sheet')
 active=None
 for data in sheet.get('data',[]):
  for rn,row in enumerate(data.get('rowData',[]),data.get('startRow',0)+1):
   cells=row.get('values',[]);v=[x.get('formattedValue','') for x in cells]
   if not v:continue
   if v[0].casefold() in MONTHS:active=MONTHS.index(v[0].casefold())+1;continue
   if len(v)<5 or not v[2] or not cells[4].get('effectiveValue',{}).get('boolValue'):continue
   match=re.fullmatch(r'\d{1,2}\.(\d{2})(?:\.(\d{4}))?',v[0]);month=int(match[1]) if match else active
   if not month:raise ValueError('Passed Novostroy review has no month')
   year=int(match[2]) if match and match[2] else 2026;period=str(year)+'-'+str(month).zfill(2);gid=sheet['properties']['sheetId'];key=(manager_id,gid,period)
   g=groups.setdefault(key,dict(report_id=manager_id,tab_id=gid,tab='Новострой',period=period,captured_at=now,items=[]));url=cells[3].get('hyperlink') or v[3]
   g['items'].append(dict(id=sha([manager_id,gid,rn,v[2],url]),text=v[2],author='',address=v[1],date=v[0],source_row=rn,review_url=url,visibility='unverified',checked_at=None))
for g in groups.values():g['snapshot_sha256']=sha({k:v for k,v in g.items() if k!='captured_at'})
manifest=dict(source_folder=str(SOURCE),prepared_at=now,groups=list(groups.values()))
path=SOURCE/'manifest.json';path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'manifest':str(path),'rows':sum(len(g['items']) for g in groups.values()),'groups':[{'project':SOURCES[g['report_id']],'period':g['period'],'rows':len(g['items']),'body_bytes':len(json.dumps(g,ensure_ascii=False).encode())} for g in groups.values()]},ensure_ascii=False))
