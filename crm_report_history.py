"""Owner-controlled report history: full source rows, monthly orders, no invented money."""
import re,uuid
from crm_core import _text,_date,_now,_copy,_safe_url,CRMConflict
SOURCES={
 '1384i0lWPjCSEFR1VzZEhJLPRU5eoqd6hKW_ShedX6F0':'ЗОВ #1',
 '1evFZ6PRtnT-1AxRZnJ5SBZEA82qKMcZ2VgjSlaQeDno':'ЗОВ #2',
 '1R3ebzI4rxnqqhqzcHHmiQamuHcw4eg1Q6n6Elo46ftA':'Новострой',
}
def source_text(value,required=False,cap=4000):
 if not isinstance(value,str) or len(value)>cap:raise ValueError('Некорректный исходный текст')
 _text(value.replace('\r',''),required,cap)  # Preserve valid source CRLF without relaxing other control checks.

MONTHS=('январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь')
VISIBILITY=('visible','hidden','unknown','unverified')
def import_report(core,body,actor):
 with core.lock,core.db:
  if not core._actor(actor):raise PermissionError('Отчёты импортирует только владелец')
  core._fields(body,('customer_id','report_id','tab_id','tab','period','snapshot_sha256','captured_at','items'),('deal_id','revision'))
  if not isinstance(body['report_id'],str) or body['report_id'] not in SOURCES:raise ValueError('Неизвестный отчёт')
  if type(body['tab_id']) is not int or body['tab_id']<0:raise ValueError('Неверный лист')
  _text(body['tab'],True,200)
  if not isinstance(body['period'],str) or not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])',body['period']):raise ValueError('Неверный период')
  if not isinstance(body['snapshot_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',body['snapshot_sha256']):raise ValueError('Неверный снимок')
  captured=_date(body['captured_at']);customer=core._scope('customers',body['customer_id'],actor)
  items=body['items']
  if not isinstance(items,list) or not 1<=len(items)<=2000:raise ValueError('Неверный набор отзывов')
  ids=set()
  for item in items:
   core._fields(item,('id','text','author','address','date','source_row','review_url','visibility','checked_at'))
   if not isinstance(item['id'],str) or not re.fullmatch('[a-f0-9]{64}',item['id']) or item['id'] in ids:raise ValueError('Неверный или повторный ключ строки')
   ids.add(item['id'])
   source_text(item['text'],True,20000)
   for key in ('author','address','date'):source_text(item[key],cap=2000)
   if type(item['source_row']) is not int or item['source_row']<1:raise ValueError('Неверная строка источника')
   _text(item['review_url'],cap=2048)
   if item['review_url'] and not _safe_url(item['review_url']):raise ValueError('Неверная ссылка на отзыв')
   if item['visibility'] not in VISIBILITY:raise ValueError('Неизвестная видимость')
   if item['checked_at'] is not None:_date(item['checked_at'])
  key=body['report_id']+':'+str(body['tab_id'])+':'+body['period'];rows=core._rows('deals');row=next((d for d in rows if d.get('report_key')==key),None)
  if row and row['customer_id']!=customer['id']:raise CRMConflict('Отчёт уже связан с другим клиентом')
  if body.get('deal_id'):
   target=core._scope('deals',body['deal_id'],actor)
   if target['customer_id']!=customer['id']:raise ValueError('Заказ относится к другому клиенту')
   if row and row['id']!=target['id']:raise CRMConflict('Этот отчёт уже связан с другим заказом')
   if target.get('report_key') not in (None,key):raise CRMConflict('У заказа уже есть другой месячный отчёт')
   row=target
  existing=bool(row)
  if row and row.get('report_key')==key and row.get('report_items')==items and row.get('report_snapshot_sha256')==body['snapshot_sha256']:return dict(deal=core._deal_output(row),created=False,unchanged=True,rows=len(items))
  if row and body.get('deal_id'):core._revision(row,body)
  if not row:
   stamp=_now();row=dict(id=uuid.uuid4().hex,customer_id=customer['id'],title=SOURCES[body['report_id']]+' · '+MONTHS[int(body['period'][5:])-1]+' '+body['period'][:4],stage='historical',amount_kopeks=None,currency='RUB',assigned_to=customer['assigned_to'],source='historical_report',historical_only=True,campaign_id=None,revision=0,created_at=stamp,updated_at=stamp,history=[])
  before=len(row.get('report_items',[]));row.update(report_key=key,report_project=SOURCES[body['report_id']],report_period=body['period'],report_items=_copy(items),report_url='https://docs.google.com/spreadsheets/d/'+body['report_id']+'/edit#gid='+str(body['tab_id']),report_tab=body['tab'],report_snapshot_sha256=body['snapshot_sha256'],report_captured_at=captured,updated_at=_now())
  if existing:row['revision']+=1
  core._event(actor,row,'report_history_imported',dict(note='Отчёт «'+body['tab']+'»: '+str(len(items))+' строк. Оплата клиентом этим отчётом не подтверждается.',source_url=row['report_url'],previous_rows=before,rows=len(items),snapshot_sha256=body['snapshot_sha256']))
  core._put('deals',row)
  return dict(deal=core._deal_output(row),created=not existing,unchanged=False,rows=len(items))

def metrics(deals):
 result=dict(rows=0,orders=0,visible=0,hidden=0,unknown=0,unverified=0,months=[],projects=[])
 months={};projects={}
 for deal in deals:
  items=deal.get('report_items',[])
  if not items:continue
  result['orders']+=1
  for item in items:
   state=item['visibility'];result['rows']+=1;result[state]+=1
   for table,key,label in ((months,deal['report_period'],deal['report_period']),(projects,deal['report_project'],deal['report_project'])):
    group=table.setdefault(key,dict(title=label,rows=0,visible=0,hidden=0,unknown=0,unverified=0));group['rows']+=1;group[state]+=1
 result['months']=[months[k] for k in sorted(months)];result['projects']=[projects[k] for k in sorted(projects)]
 return result
