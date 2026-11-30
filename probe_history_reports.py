"""Read-only authorized report inventory. Raw contents stay private."""
import sys,json,re
from pathlib import Path
from urllib.request import Request as HTTPRequest,urlopen
from urllib.parse import urlencode
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
sys.path.insert(0,'C:/Users/coolf/repustar-parser-panel')
import maps_reader as m
IDS={'zov1':'1384i0lWPjCSEFR1VzZEhJLPRU5eoqd6hKW_ShedX6F0','zov2':'1evFZ6PRtnT-1AxRZnJ5SBZEA82qKMcZ2VgjSlaQeDno','manager':'1R3ebzI4rxnqqhqzcHHmiQamuHcw4eg1Q6n6Elo46ftA'}
ROOT=Path('C:/Users/coolf/repustar-parser-panel/.private/report-history-migration');ROOT.mkdir(parents=True,exist_ok=True)
class Bounded(Request):
 def __call__(self,*a,**kw):kw['timeout']=15;return super().__call__(*a,**kw)
with m.p.google_dns_guard():
 c=Credentials.from_authorized_user_file(m.p.TOKEN_PATH)
 if not c.valid:c.refresh(Bounded())
 def read(url):
  with urlopen(HTTPRequest(url,headers={'Authorization':'Bearer '+c.token}),timeout=25) as r:return json.load(r)
 output={}
 for key,sid in IDS.items():
  meta=read('https://sheets.googleapis.com/v4/spreadsheets/'+sid+'?'+urlencode({'fields':'spreadsheetId,properties(title),sheets(properties(sheetId,title))'}))
  names=[s['properties']['title'] for s in meta['sheets']]
  selected=[n for n in names if (key=='manager' and n in ('ЗОВ #1','ЗОВ #2','Новострой')) or (key!='manager' and any(v in n.lower() for v in ('июль','август','сентябр'))) ]
  params=[('ranges',"'"+n.replace("'","''")+"'!A1:Z3000") for n in selected]+[('valueRenderOption','FORMATTED_VALUE')]
  data=read('https://sheets.googleapis.com/v4/spreadsheets/'+sid+'/values:batchGet?'+urlencode(params)) if selected else {'valueRanges':[]}
  (ROOT/(key+'.json')).write_text(json.dumps({'meta':meta,'values':data},ensure_ascii=False,indent=2),encoding='utf-8')
  summaries=[]
  for item in data.get('valueRanges',[]):
   rows=item.get('values',[])
   headings=[{'row':i+1,'cells':row} for i,row in enumerate(rows[:12]) if sum(bool(re.fullmatch(r'(?i)(дата|салон|адрес|текст|имя|менеджер|ссылка|инфо|прошел|оплачено|сумма|цена)',str(v).strip())) for v in row)>=2]
   summaries.append({'range':item['range'],'rows':len(rows),'headers':headings})
  output[key]={'title':meta['properties']['title'],'tabs':names,'selected':summaries}
 print(json.dumps(output,ensure_ascii=False))
