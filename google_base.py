"""Fixed-authority read-only Google mirror. No Google write operations."""
import json, threading, os, re, math, hashlib, subprocess
import maps_reader as m
from urllib.parse import urlencode

SHEET_ID=m.p.SHEET_ID
RANGE="'Заказчики'!A1:N10000"
HEADERS=['№','Название','Сайт','Ссылка ЯК','Оценка','Отзывов','Точек','Номер','Почта для сотрудничества','Адрес','Статус','Добавлен','Примечание','Вердикт']

@m.p.google_dns_guard()
def read_native():
    # This code executes only in the existing Google-enabled interpreter.
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from urllib.request import Request as HTTPRequest, urlopen
    class BoundedRequest(Request):
        def __call__(self,*args,**kwargs):
            kwargs['timeout']=15; return super().__call__(*args,**kwargs)
    creds=Credentials.from_authorized_user_file(m.p.TOKEN_PATH)
    if not creds.valid: creds.refresh(BoundedRequest())
    fields='sheets(properties(sheetId,title),data(startRow,rowData(values(formattedValue,hyperlink,userEnteredValue,textFormatRuns(format(link))))))'
    url='https://sheets.googleapis.com/v4/spreadsheets/'+SHEET_ID+'?'+urlencode(dict(ranges=RANGE,fields=fields))
    request=HTTPRequest(url,headers={'Authorization':'Bearer '+creds.token},method='GET')
    with urlopen(request,timeout=20) as response:
        raw=response.read(8000001)
    if len(raw)>8000000: raise ValueError('Base response limit')
    return json.loads(raw)

def read_authority():
    env=os.environ.copy(); env.pop('PYTHONPATH',None); env['PYTHONIOENCODING']='utf-8'
    result=subprocess.run([m.p.GOOGLE_PYTHON,str(Path(__file__).resolve()),'--read-base'],capture_output=True,timeout=45,env=env)
    if result.returncode: raise ValueError('Read unavailable')
    return json.loads(result.stdout)

def display(cell):
    return str(cell.get('formattedValue',''))

def links(cell):
    candidates=[cell.get('hyperlink')]
    candidates += [run.get('format',{}).get('link',{}).get('uri') for run in cell.get('textFormatRuns',[])]
    formula=cell.get('userEnteredValue',{}).get('formulaValue','')
    # Literal-only HYPERLINK; never evaluate formulas, concatenations or functions.
    match=re.fullmatch(r'(?is)=HYPERLINK\(\s*"((?:[^"\r\n]|"")+)"\s*[,;]\s*"(?:[^"\r\n]|"")*"\s*\)',formula)
    if match: candidates.append(match[1].replace('""','"'))
    candidates.append(display(cell))
    return list(dict.fromkeys(v for v in candidates if m.safe_link(v)))

def number(value,hi,integer=False):
    try:
        if isinstance(value,bool): return None
        n=float(str(value).strip().replace(',','.').replace('\u00a0','').replace(' ',''))
        if not math.isfinite(n) or not 0<=n<=hi or (integer and not n.is_integer()): return None
        return int(n) if integer else n
    except (ValueError,TypeError): return None

def parse_grid(payload):
    sheets=[s for s in payload.get('sheets',[]) if s.get('properties',{}).get('title')=='Заказчики']
    if len(sheets)!=1: raise ValueError('Authority tab missing')
    sheet=sheets[0]; data=sheet.get('data',[])
    if len(data)!=1 or data[0].get('startRow',0)!=0: raise ValueError('Authority range missing')
    rows=data[0].get('rowData',[])
    if not rows: raise ValueError('Authority headers missing')
    header=[display(c).strip() for c in rows[0].get('values',[])]
    required=[h for h in HEADERS if h!='№']
    if any(header.count(h)!=1 for h in required) or header.count('№')>1: raise ValueError('Authority headers invalid')
    idx={h:header.index(h) for h in HEADERS if h in header}; result=[]
    for rownum,row in enumerate(rows[1:],2):
        cells=row.get('values',[])
        def cell(h): return cells[idx[h]] if h in idx and idx[h]<len(cells) else {}
        source={h:display(cell(h)) for h in HEADERS}
        if not source['Название'].strip(): continue
        site=next(iter(links(cell('Сайт'))),None); maps=next(iter(links(cell('Ссылка ЯК'))),None)
        if m.p.domain(maps) not in ('yandex.ru','yandex.com','yandex.by','yandex.kz','yandex.uz','maps.yandex.ru','maps.yandex.com'): maps=None
        org=re.search(r'/org/(?:[^/]+/)?(\d+)(?:/|$|[?#])',maps or '')
        identity='org:'+org[1] if org else 'site:'+m.p.domain(site) if site else 'company:'+m.p.norm(source['Название'])
        key=identity if org else 'base:'+hashlib.sha256(identity.encode()).hexdigest()[:24]
        result.append(dict(key=key,identity=identity,name=source['Название'],site=site,maps_url=maps,rating=number(source['Оценка'],5),reviews=number(source['Отзывов'],10**9,True),branches_source=number(source['Точек'],10000,True),city='',category='',address=source['Адрес'],phones=[source['Номер']] if source['Номер'] else [],emails=[source['Почта для сотрудничества']] if source['Почта для сотрудничества'] else [],telegram=[],whatsapp=[],vk=[],notes=[],evidence=[],source_fields=source,source_cells={h:cell(h) for h in HEADERS},source_status=source['Статус'],source_row=rownum,source_url='https://docs.google.com/spreadsheets/d/'+SHEET_ID+'/edit#gid='+str(sheet['properties']['sheetId'])+'&range=A'+str(rownum)+':N'+str(rownum),origin='google_base',source_disclaimer='Из вашей таблицы; не новая проверка',new_customer=False))
    from collections import Counter
    counts=Counter(r['identity'] for r in result); occurrences=Counter()
    for row in result:
        if counts[row['identity']]>1:
            suffix=hashlib.sha256(json.dumps(row['source_fields'],ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:16]
            row['key']+=':'+suffix
            occurrences[row['key']]+=1
            if occurrences[row['key']]>1: row['key']+=':'+str(occurrences[row['key']])
    return result
from pathlib import Path

class Mirror:
    def __init__(self,path):
        self.path=Path(path)/'base-mirror.json'; self.lock=threading.Lock(); self.reader=read_authority
    def refresh(self):
        from server import Conflict
        if not self.lock.acquire(blocking=False): raise Conflict('База уже обновляется')
        try:
            try:
                rows=parse_grid(self.reader())
                snapshot=dict(state='ready',stale=False,refreshed_at=m.p.stamp(),rows=rows,error=None,source=dict(sheet_id=SHEET_ID,tab='Заказчики',range=RANGE),row_count=len(rows))
            except Exception:
                snapshot=self.snapshot()|dict(state='error',stale=True,error='Google-база недоступна. Последний снимок сохранён; это не пустая успешная база.',attempted_at=m.p.stamp())
            tmp=self.path.with_suffix('.tmp'); tmp.write_text(json.dumps(snapshot,ensure_ascii=False,allow_nan=False),encoding='utf-8'); os.replace(tmp,self.path)
            return snapshot
        finally: self.lock.release()
    def snapshot(self):
        if not self.path.exists():
            return dict(state='missing',stale=True,refreshed_at=None,rows=[],error=None)
        try:
            from datetime import datetime, timezone
            if self.path.stat().st_size>16000000: raise ValueError('Cache limit')
            data=json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data,dict) or data.get('state') not in ('ready','error') or not isinstance(data.get('rows'),list) or 'refreshed_at' not in data or type(data.get('stale')) is not bool: raise ValueError('Invalid cache')
            if data.get('row_count',len(data['rows']))!=len(data['rows']): raise ValueError('Invalid count')
            if any(not isinstance(r,dict) or not isinstance(r.get('key'),str) or not isinstance(r.get('source_fields'),dict) for r in data['rows']): raise ValueError('Invalid source rows')
            if data.get('refreshed_at'):
                age=(datetime.now(timezone.utc)-datetime.fromisoformat(data['refreshed_at'].replace('Z','+00:00'))).total_seconds()
                data['stale']=bool(data.get('stale')) or age>86400 or age<0
            return data
        except (ValueError,OSError,TypeError,AttributeError):
            return dict(state='error',stale=True,refreshed_at=None,rows=[],error='Локальный снимок недоступен; обновите базу')

if __name__=='__main__':
    try:
        if __import__('sys').argv[1:]!=['--read-base']: raise ValueError('Invalid operation')
        print(json.dumps(read_native(),ensure_ascii=False,allow_nan=False))
    except Exception:
        raise SystemExit(2)
