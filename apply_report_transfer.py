"""Approved, repeat-safe local CRM transfer; Google is not written."""
import json,re
from pathlib import Path
from urllib.request import Request,urlopen
from crm_report_history import SOURCES,MONTHS
ROOT=Path(__file__).parent;BASE='http://127.0.0.1:8766';SOURCE=ROOT/'.private/crm-report-transfer/source-20261017-184601'
def api(path,body=None):
 data=None if body is None else json.dumps(body,ensure_ascii=False).encode();assert data is None or len(data)<=1048576
 headers={'Origin':BASE,'Content-Type':'application/json','X-Repustar-Request':'1'}
 with urlopen(Request(BASE+path,data=data,headers=headers),timeout=30) as r:return json.load(r)
def get():return api('/api/crm/workspace')
def run():
 assert api('/api/crm/session')['auth_mode']=='local_owner','Owner auth is configured; stop, do not bypass'
 before=get();assert 'review_history' in before['analytics'],'Updated server is not running';legacy={p:api(p) for p in ('/api/jobs','/api/leads','/api/base')}
 manifest=json.loads((SOURCE/'manifest.json').read_text(encoding='utf-8'));customers={}
 for project,names in {'ЗОВ #1':('Кухни Зов','ЗОВ #1'),'ЗОВ #2':('ЗОВ #2',),'Новострой':('Новострой (ЗОВ)','Новострой')}.items():
  matches=[c for c in get()['customers'] if c['name'] in names]
  assert len(matches)<=1,('Ambiguous customer',project)
  if not matches:
   assert project=='ЗОВ #2','Known customer missing; stop'
   matches=[api('/api/crm/customers/create',{'name':'ЗОВ #2','notes':'Заказчик из отчёта №2. Исторические отзывы импортированы отдельно от подтверждений оплаты.'})['customer']]
  customers[project]=matches[0]['id']
 outcomes=[]
 for source in manifest['groups']:
  body=dict(source,customer_id=customers[SOURCES[source['report_id']]]);workspace=get();key=body['report_id']+':'+str(body['tab_id'])+':'+body['period'];existing=next((d for d in workspace['deals'] if d.get('report_key')==key),None)
  if not existing:
   month=MONTHS[int(body['period'][5:])-1]
   candidates=[d for d in workspace['deals'] if d['customer_id']==body['customer_id'] and not d.get('report_key') and re.search(r'\b'+re.escape(month)+r'\b',d['title'].casefold()) and (not re.search(r'\b20\d{2}\b',d['title']) or body['period'][:4] in d['title'])]
   assert len(candidates)<=1,'Ambiguous existing monthly order; stop'
   existing=candidates[0] if candidates else None
  if existing:body.update(deal_id=existing['id'],revision=existing['revision'])
  result=api('/api/crm/reports/import',body);actual=next(d for d in get()['deals'] if d['id']==result['deal']['id']);assert actual['report_items']==source['items'];assert actual['report_period']==source['period']
  if existing:
   for field in ('title','stage','amount_kopeks','source','customer_id','assigned_to'):assert actual[field]==existing[field],('User field changed',field)
  repeated=api('/api/crm/reports/import',body);assert repeated['unchanged'] is True;assert repeated['deal']['id']==actual['id']
  outcomes.append(dict(project=SOURCES[source['report_id']],period=source['period'],rows=len(actual['report_items']),deal_id=actual['id'],created=result['created'],reused_manual=bool(existing and not existing.get('historical_only'))))
 final=get();expected=sum(len(g['items']) for g in manifest['groups']);assert final['analytics']['review_history']['rows']==expected
 for path,old in legacy.items():assert api(path)==old,('Legacy data unexpectedly changed',path)
 assert final['analytics']['received_kopeks']==before['analytics']['received_kopeks'],'Recorded revenue changed without a payment request'
 summary=dict(rows=expected,orders=len(outcomes),created=sum(o['created'] for o in outcomes),reused_manual=sum(o['reused_manual'] for o in outcomes),groups=outcomes,analytics=final['analytics']['review_history'],recorded_revenue_kopeks=final['analytics']['received_kopeks'],legacy_unchanged=True,google_writes=False,payment_writes=False,idempotency_readback=True)
 (SOURCE/'applied.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':run()
