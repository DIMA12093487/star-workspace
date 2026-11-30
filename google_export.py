"""Explicit Google Sheets export of a saved job. Never modifies the lead base."""
import hashlib
import json
import math
import re
from export_titles import export_title
from exports import HEADERS, _snapshot, _table_row

ID_RE=re.compile(r'[A-Za-z0-9_-]{20,160}\Z')
class GoogleExportError(RuntimeError):pass
class CreateRejected(GoogleExportError):pass

def _table(job):
    rows=_snapshot(job)['results']
    if not rows:raise ValueError('Нет сохранённых результатов для экспорта')
    if len(rows)>5000:raise ValueError('Слишком много строк для одного экспорта')
    return [list(HEADERS)]+[_table_row(r) for r in rows]

def _title(job):
    return export_title(job)

def create_payload(job):
    table=_table(job);data=[]
    for ri,values in enumerate(table):
        cells=[]
        for ci,value in enumerate(values):
            fmt={'verticalAlignment':'TOP','wrapStrategy':'WRAP'}
            if value is None:cell={}
            elif type(value) in (int,float) and math.isfinite(value):
                cell={'userEnteredValue':{'numberValue':value}};fmt['numberFormat']={'type':'NUMBER','pattern':'0.0' if ci==7 else '0'}
            else:
                text=str(value)
                if len(text)>50000:raise ValueError('Текст превышает лимит ячейки Google')
                cell={'userEnteredValue':{'stringValue':text}};fmt['numberFormat']={'type':'TEXT'}
            if ri==0:fmt.update(backgroundColor={'red':.14,'green':.27,'blue':.41},textFormat={'bold':True,'foregroundColor':{'red':1,'green':1,'blue':1}})
            cell['userEnteredFormat']=fmt;cells.append(cell)
        data.append({'values':cells})
    widths=[240,200,140,340,200,240,260,90,90,300,240,240,240,210]
    return {'properties':{'title':_title(job),'locale':'ru_RU','timeZone':'Europe/Moscow'},'sheets':[{
        'properties':{'sheetId':0,'title':'Результаты','gridProperties':{'rowCount':max(len(table),100),'columnCount':14,'frozenRowCount':1}},
        'data':[{'startRow':0,'startColumn':0,'rowData':data,'columnMetadata':[{'pixelSize':w} for w in widths]}],
        'basicFilter':{'range':{'sheetId':0,'startRowIndex':0,'endRowIndex':len(table),'startColumnIndex':0,'endColumnIndex':14}}
    }]}

def verify_sheet(document,spreadsheet_id,table,title):
    if document.get('spreadsheetId')!=spreadsheet_id or document.get('properties',{}).get('title')!=title:raise GoogleExportError('Google-таблица не прошла проверку идентичности')
    sheets=[s for s in document.get('sheets',[]) if s.get('properties',{}).get('sheetId')==0 and s.get('properties',{}).get('title')=='Результаты']
    if len(sheets)!=1 or sheets[0]['properties'].get('gridProperties',{}).get('frozenRowCount')!=1:raise GoogleExportError('Не удалось проверить лист Google-таблицы')
    blocks=sheets[0].get('data',[])
    if len(blocks)!=1 or blocks[0].get('startRow',0)!=0 or blocks[0].get('startColumn',0)!=0:raise GoogleExportError('Не удалось прочитать сохранённый диапазон')
    actual=blocks[0].get('rowData',[])
    for ri,row in enumerate(table):
        cells=actual[ri].get('values',[]) if ri<len(actual) else []
        for ci,value in enumerate(row):
            got=cells[ci].get('userEnteredValue',{}) if ci<len(cells) else {}
            expected={} if value is None or value=='' else {'numberValue':value} if type(value) in (int,float) else {'stringValue':str(value)}
            # Google omits empty string cells on readback.
            if value=='':got={} if got in ({},{'stringValue':''}) else got
            if got!=expected:raise GoogleExportError('Содержимое Google-таблицы отличается от результатов; повторная запись не выполнялась')

class GoogleExportService:
    def __init__(self,store,transport=None):
        import threading
        self.store=store;self.transport=transport or run_worker
        with store.lock,store.db:
            if not hasattr(store,'_google_export_lock'):store._google_export_lock=threading.Lock()
            self.lock=store._google_export_lock
            store.db.execute('CREATE TABLE IF NOT EXISTS google_exports (key TEXT PRIMARY KEY,data TEXT NOT NULL)')
    def _load(self,key):
        with self.store.lock:
            row=self.store.db.execute('SELECT data FROM google_exports WHERE key=?',(key,)).fetchone()
            return json.loads(row[0]) if row else None
    def _save(self,key,value):
        with self.store.lock,self.store.db:self.store.db.execute('INSERT OR REPLACE INTO google_exports VALUES (?,?)',(key,json.dumps(value,ensure_ascii=False,allow_nan=False)))
    def export(self,job_id):
        if not isinstance(job_id,str) or not re.fullmatch(r'[a-f0-9]{32}',job_id):raise ValueError('Неверный поиск')
        return self._export_snapshot(lambda:self.store.get(job_id),lambda job:job_id)
    def export_selected(self,selection):
        from selection_exports import selected_snapshot,validate_selection
        refs=validate_selection(selection)
        return self._export_snapshot(lambda:selected_snapshot(self.store,refs),lambda job:['selected',job['selection'],job['results']])
    def export_leads_snapshot(self,snapshot):
        """Snapshot resolved by the local catalog export handler, not by the client."""
        return self._export_snapshot(lambda:snapshot,lambda job:['leads',job['selection'],job['results']])
    def _export_snapshot(self,resolve,identity):
        # Internal resolver only: HTTP callers can supply references, never rows.
        from server import Conflict
        if not self.lock.acquire(blocking=False):raise Conflict('Экспорт Google уже выполняется')
        try:
            job=resolve();table=_table(job);job_id=job['id']
            key=hashlib.sha256(json.dumps([identity(job),table],ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()
            saved=self._load(key);cached=bool(saved and saved.get('spreadsheet_id'))
            if saved and not saved.get('spreadsheet_id') and saved.get('state')!='rejected':raise GoogleExportError('Результат создания таблицы не подтверждён. Автоповтор остановлен, чтобы не создать дубликат; проверьте Google Диск')
            if not cached:
                body=create_payload(job);saved={'state':'creating','job_id':job_id,'title':body['properties']['title'],'rows':len(table)-1};self._save(key,saved)
                try:
                    response=self.transport({'action':'create','payload':body});sid=response.get('spreadsheetId')
                    if not isinstance(sid,str) or not ID_RE.fullmatch(sid):raise GoogleExportError('Google не подтвердил идентификатор новой таблицы')
                    import maps_reader as m
                    if sid==m.p.SHEET_ID:raise GoogleExportError('Изменение основной базы запрещено')
                except CreateRejected:
                    saved['state']='rejected';self._save(key,saved);raise
                except Exception:
                    saved['state']='unknown';self._save(key,saved)
                    raise GoogleExportError('Создание Google-таблицы не подтверждено; автоматический повтор отключён, чтобы не создать дубликат') from None
                saved.update(state='created',spreadsheet_id=sid);self._save(key,saved)
            sid=saved['spreadsheet_id']
            try:
                document=self.transport({'action':'read','spreadsheet_id':sid,'row_count':len(table)})
                verify_sheet(document,sid,table,saved['title'])
            except GoogleExportError:raise
            except Exception:raise GoogleExportError('Таблица создана, но обратное чтение пока недоступно. Повтор проверит ту же таблицу, не создавая новую') from None
            saved['state']='verified';self._save(key,saved)
            return {'spreadsheet_id':sid,'spreadsheet_url':'https://docs.google.com/spreadsheets/d/'+sid+'/edit#gid=0','title':saved['title'],'rows':len(table)-1,'cached':cached,'verified':True,'sharing_changed':False}
        finally:self.lock.release()

def run_worker(request):
    import os,subprocess,sys
    from pathlib import Path
    raw=json.dumps(request,ensure_ascii=False,allow_nan=False).encode()
    if len(raw)>4_000_000:raise ValueError('Слишком большой экспорт')
    env=os.environ.copy();env.pop('PYTHONPATH',None);env['PYTHONIOENCODING']='utf-8'
    try:done=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker'],input=raw,capture_output=True,env=env,timeout=55)
    except subprocess.TimeoutExpired:raise GoogleExportError('Google не ответил в отведённое время') from None
    except OSError:raise CreateRejected('Не удалось запустить Google-экспорт') from None
    try:result=json.loads(done.stdout)
    except (ValueError,UnicodeError):raise GoogleExportError('Не удалось подтвердить ответ Google') from None
    if done.returncode or not result.get('ok'):
        cls=CreateRejected if result.get('definite') else GoogleExportError
        raise cls(result.get('error','Google-экспорт недоступен'))
    return result['data']

def native(request,api=None):
    import maps_reader as m
    from urllib.parse import urlencode
    if not isinstance(request,dict):raise ValueError('Неверный запрос экспорта')
    action=request.get('action')
    if action=='create' and set(request)=={'action','payload'}:
        body=request['payload']
        if not isinstance(body,dict) or set(body)!={'properties','sheets'}:raise ValueError('Неверный формат таблицы')
        return (api or _google_request)('POST','/v4/spreadsheets?fields=spreadsheetId,spreadsheetUrl,properties',body)
    if action=='read' and set(request)=={'action','spreadsheet_id','row_count'}:
        sid=request['spreadsheet_id'];count=request['row_count']
        if not isinstance(sid,str) or not ID_RE.fullmatch(sid) or sid==m.p.SHEET_ID or type(count)is not int or not 2<=count<=5001:raise ValueError('Разрешено чтение только результата экспорта')
        fields='spreadsheetId,properties(title),sheets(properties(sheetId,title,gridProperties(frozenRowCount)),data(startRow,startColumn,rowData(values(userEnteredValue))))'
        path='/v4/spreadsheets/'+sid+'?'+urlencode({'ranges':"'Результаты'!A1:N"+str(count),'fields':fields})
        return (api or _google_request)('GET',path)
    raise ValueError('Неизвестная операция экспорта')

def _google_request(method,path,body=None):
    import maps_reader as m
    from google.oauth2.credentials import Credentials
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request as AuthRequest
    from urllib.request import Request,urlopen
    class BoundedRequest(AuthRequest):
        def __call__(self,*args,**kwargs):kwargs['timeout']=15;return super().__call__(*args,**kwargs)
    with m.p.google_dns_guard():
        creds=Credentials.from_authorized_user_file(m.p.TOKEN_PATH)
        if not creds.has_scopes(['https://www.googleapis.com/auth/spreadsheets']):raise CreateRejected('Нет разрешения на создание Google-таблиц')
        try:
            if not creds.valid:creds.refresh(BoundedRequest())
        except RefreshError:
            raise CreateRejected('Доступ Google истёк или отозван; нужна повторная авторизация. Таблица не создавалась') from None
        headers={'Authorization':'Bearer '+creds.token}
        data=None
        if body is not None:data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode();headers['Content-Type']='application/json'
        req=Request('https://sheets.googleapis.com'+path,data=data,headers=headers,method=method)
        with urlopen(req,timeout=25) as response:raw=response.read(8_000_001)
        if len(raw)>8_000_000:raise GoogleExportError('Ответ Google превышает допустимый размер')
        try:return json.loads(raw)
        except (ValueError,UnicodeError):raise GoogleExportError('Ответ Google после запроса не подтверждён; повторное создание небезопасно') from None

def _main():
    import sys
    from urllib.error import HTTPError
    if sys.argv[1:]!=['--worker']:raise SystemExit(2)
    request={}
    try:
        raw=sys.stdin.buffer.read(4_000_001)
        if len(raw)>4_000_000:raise ValueError('Слишком большой запрос')
        request=json.loads(raw);data=native(request);result={'ok':True,'data':data}
    except CreateRejected as exc:result={'ok':False,'definite':True,'error':str(exc)}
    except ValueError:result={'ok':False,'definite':True,'error':'Некорректные параметры Google-экспорта'}
    except HTTPError as exc:
        definite=request.get('action')=='create' and exc.code in (400,401,403,404,413,422,429)
        result={'ok':False,'definite':definite,'error':'Google отклонил запрос экспорта (HTTP '+str(exc.code)+')'}
    except Exception:result={'ok':False,'definite':False,'error':'Google-экспорт недоступен; содержимое ответа и данные доступа скрыты'}
    sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(result,ensure_ascii=False,allow_nan=False))

if __name__=='__main__':_main()
