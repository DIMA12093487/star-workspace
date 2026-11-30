"""TESTONLY fixtures; every workspace is temporary, never production."""
import unittest, tempfile, threading, json, http.client
from pathlib import Path
import server

HEADERS=['№','Название','Сайт','Ссылка ЯК','Оценка','Отзывов','Точек','Номер','Почта для сотрудничества','Адрес','Статус','Добавлен','Примечание','Вердикт']
def grid(name='TESTONLY company'):
    values=['1',name,'Website','Map','4,2','125','4','+70000000000','TESTONLY marketing role','TESTONLY address','TESTONLY existing client','2026-01-01','TESTONLY note @not_a_contact','TESTONLY verdict']
    cells=[{'formattedValue':v} for v in values]
    cells[2].update(hyperlink='https://testonly.example',userEnteredValue={'formulaValue':'=HYPERLINK("https://testonly.example";"Website")'})
    cells[3]['hyperlink']='https://yandex.ru/maps/org/testonly/987654321'
    return {'sheets':[{'properties':{'sheetId':7,'title':'Заказчики'},'data':[{'startRow':0,'rowData':[{'values':[{'formattedValue':v} for v in HEADERS]},{'values':cells}]}]}]}

class SourceParsing(unittest.TestCase):
    def test_duplicate_source_rows_keep_stable_keys_when_rows_move(self):
        import copy, google_base as b
        payload=grid(); rows=payload['sheets'][0]['data'][0]['rowData']
        other=copy.deepcopy(rows[1]); other['values'][12]['formattedValue']='TESTONLY different note'; rows.append(other)
        first={r['source_fields']['Примечание']:r['key'] for r in b.parse_grid(payload)}
        rows[1:]=reversed(rows[1:])
        second={r['source_fields']['Примечание']:r['key'] for r in b.parse_grid(payload)}
        self.assertEqual(first,second); self.assertEqual(len(set(first.values())),2)

    def test_source_identity_uses_real_maps_host_and_named_headers(self):
        import google_base as b
        payload=grid(); rows=payload['sheets'][0]['data'][0]['rowData']; cells=rows[1]['values']
        cells[3]['hyperlink']='https://testonly.example/org/fake/123456'
        cells[4]['formattedValue']=''; cells[5]['formattedValue']='-1'; cells[6]['formattedValue']='2.5'
        rows[0]['values'].reverse(); cells.reverse()
        row=b.parse_grid(payload)[0]
        self.assertEqual(row['identity'],'site:testonly.example'); self.assertIsNone(row['maps_url'])
        self.assertIsNone(row['rating']); self.assertIsNone(row['reviews']); self.assertIsNone(row['branches_source'])
        self.assertEqual(row['source_fields']['Оценка'],'')
        self.assertEqual(b.links({'userEnteredValue':{'formulaValue':'=HYPERLINK("https://testonly.example";"TESTONLY")'}}),['https://testonly.example'])
        self.assertEqual(b.links({'userEnteredValue':{'formulaValue':'=HYPERLINK("https://testonly.example"&A1;"TESTONLY")'}}),[])
        self.assertEqual(b.links({'hyperlink':'javascript:alert(1)'}),[])
        self.assertIsNone(b.number('NaN',5)); self.assertIsNone(b.number('5.1',5))

class NativeBoundary(unittest.TestCase):
    def test_read_request_field_mask_is_balanced_and_fixed(self):
        import ast, google_base
        tree=ast.parse(Path(google_base.__file__).read_text(encoding='utf-8'))
        node=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='fields' for t in n.targets))
        mask=ast.literal_eval(node.value)
        self.assertEqual(mask.count('('),mask.count(')'))
        self.assertEqual(google_base.RANGE,"'Заказчики'!A1:N10000")

class BaseHTTP(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.store=server.Store(self.tmp.name)
        self.manager=server.Manager(self.store); self.http=server.make_server(self.manager,0)
        self.thread=threading.Thread(target=self.http.serve_forever); self.thread.start()
    def tearDown(self):
        self.http.shutdown(); self.http.server_close(); self.thread.join(); self.manager.close(); self.store.close(); self.tmp.cleanup()
    def request(self,path,body=None,guard=True):
        conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=55)
        headers={}
        if body is not None:
            headers={'Content-Type':'application/json'}
            if guard: headers.update({'Origin':'http://127.0.0.1:'+str(self.http.server_port),'X-Repustar-Request':'1'})
        try:
            conn.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers)
            response=conn.getresponse(); return response.status,json.loads(response.read())
        finally: conn.close()
    def test_explicit_refresh_preserves_source_and_is_passive_afterwards(self):
        self.store.base.reader=lambda:grid()
        self.assertEqual(self.request('/api/base/refresh',{},guard=False)[0],403)
        self.assertEqual(self.request('/api/base/refresh',{'url':'bad'})[0],400)
        status,data=self.request('/api/base/refresh',{})
        self.assertEqual(status,200); self.assertEqual(data['state'],'ready')
        self.assertFalse(data['stale']); self.assertEqual(len(data['rows']),1)
        row=data['rows'][0]; self.assertEqual(row['key'],'org:987654321')
        self.assertEqual(row['source_fields']['Примечание'],'TESTONLY note @not_a_contact')
        self.assertEqual(row['source_status'],'TESTONLY existing client')
        self.assertEqual(row['source_fields']['Почта для сотрудничества'],'TESTONLY marketing role')
        self.assertEqual(row['rating'],4.2); self.assertEqual(row['branches_source'],4)
        self.assertEqual(row['site'],'https://testonly.example'); self.assertEqual(row['telegram'],[])
        self.assertEqual(row['source_row'],2); self.assertIn('range=A2:N2',row['source_url'])
        self.store.base.reader=lambda:(_ for _ in ()).throw(AssertionError('GET must not read Google'))
        self.assertEqual(self.request('/api/base')[1],data)
        self.assertEqual(self.store.leads(),[])

    def test_refresh_failure_keeps_old_snapshot_and_sanitizes_errors(self):
        self.store.base.reader=lambda:grid()
        old=self.request('/api/base/refresh',{})[1]
        self.store.base.reader=lambda:(_ for _ in ()).throw(RuntimeError('TESTONLY secret credential details'))
        status,data=self.request('/api/base/refresh',{})
        self.assertEqual(status,502); self.assertEqual(data['state'],'error'); self.assertTrue(data['stale'])
        self.assertEqual(data['rows'],old['rows']); self.assertEqual(data['refreshed_at'],old['refreshed_at'])
        self.assertNotIn('secret',json.dumps(data)); self.assertEqual(self.request('/api/base')[1],data)
        self.assertTrue(self.request('/api/base/refresh',{'extra':True})[0],400)

    def test_selected_base_import_is_atomic_trusted_and_idempotent(self):
        self.store.base.reader=lambda:grid()
        source=self.request('/api/base/refresh',{})[1]['rows'][0]; key=source['key']
        self.assertEqual(self.request('/api/base/import',{'keys':[key,'invalid']})[0],400)
        self.assertEqual(self.store.leads(),[])
        self.assertEqual(self.request('/api/base/import',{'keys':[key],'name':'forged'})[0],400)
        status,data=self.request('/api/base/import',{'keys':[key]})
        self.assertEqual(status,200); self.assertEqual(data['imported'],1)
        lead=self.request('/api/leads')[1][0]
        self.assertEqual(lead['source_fields'],source['source_fields']); self.assertEqual(lead['stage'],'hold')
        self.assertFalse(lead['new_customer']); self.assertEqual(lead['origin'],'google_base')
        self.assertIsNotNone(lead['source_refreshed_at']); self.assertEqual(lead['history'],[])
        self.assertEqual(self.request('/api/base/import',{'keys':[key]})[1]['duplicates'],1)
        self.assertEqual(len(self.store.leads()),1)
        self.assertEqual(self.request('/api/base')[1]['rows'][0],source)

    def test_corrupt_cache_is_error_not_ready_or_silently_empty(self):
        self.store.base.path.write_text('{}',encoding='utf-8')
        status,data=self.request('/api/base')
        self.assertEqual(status,200); self.assertEqual(data.get('state'),'error'); self.assertTrue(data['stale'])
        self.assertEqual(self.request('/api/base/import',{'keys':['TESTONLY']})[0],400)

    def test_old_cache_is_stale_without_network_and_survives_reopen(self):
        self.store.base.reader=lambda:grid(); data=self.store.base.refresh()
        data['refreshed_at']='2000-01-01T00:00:00+00:00'
        self.store.base.path.write_text(json.dumps(data),encoding='utf-8')
        status,old=self.request('/api/base'); self.assertEqual(status,200); self.assertTrue(old['stale'])
        from google_base import Mirror
        self.assertEqual(Mirror(self.tmp.name).snapshot()['rows'],data['rows'])

    def test_passive_base_is_missing_not_successfully_empty(self):
        status,data=self.request('/api/base')
        self.assertEqual(status,200)
        self.assertEqual(data['state'],'missing'); self.assertTrue(data['stale'])
        self.assertIsNone(data['refreshed_at']); self.assertEqual(data['rows'],[])
        self.assertEqual(self.store.leads(),[])
