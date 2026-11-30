"""TESTONLY full HTTP acceptance; no production workspace or external services."""
import json,threading,tempfile,uuid,io,zipfile
from pathlib import Path
from urllib.request import build_opener,HTTPCookieProcessor,Request
from urllib.error import HTTPError
from http.cookiejar import CookieJar
from server import Store,Manager,make_server
from test_crm_documents import ISSUER,REQUISITES

def run():
    with tempfile.TemporaryDirectory(prefix='crm-http-acceptance-TESTONLY-') as td:
        store=Store(td);manager=Manager(store);http=make_server(manager,0)
        thread=threading.Thread(target=http.serve_forever);thread.start()
        base='http://127.0.0.1:'+str(http.server_port)
        owner=build_opener(HTTPCookieProcessor(CookieJar()));employee=build_opener(HTTPCookieProcessor(CookieJar()))
        def api(client,path,body=None,expected=200):
            request=Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Origin':base,'X-Repustar-Request':'1','Content-Type':'application/json'},method='GET' if body is None else 'POST')
            try:
                with client.open(request,timeout=12) as r:raw=r.read();status=r.status;content_type=r.headers.get('Content-Type','')
            except HTTPError as e:raw=e.read();status=e.code;content_type=e.headers.get('Content-Type','')
            assert status==expected,(path,status,raw[:250])
            return json.loads(raw) if 'application/json' in content_type else raw
        try:
            api(owner,'/api/crm/auth/setup',dict(login='test-owner',password='TESTONLY-Owner-Password-2026',name='TESTONLY Owner'))
            a=api(owner,'/api/crm/customers/create',dict(name='TESTONLY Visible',phone='',email='',notes='saved'))['customer']
            b=api(owner,'/api/crm/customers/create',dict(name='TESTONLY Private'))['customer']
            invite=api(owner,'/api/crm/users/invite',dict(login='test-manager',name='TESTONLY Manager'))
            token=invite['invite_path'].split('invite=',1)[1]
            actor=api(employee,'/api/crm/auth/accept-invite',dict(token=token,password='TESTONLY-Manager-Password-2026'))['actor']
            a=api(owner,'/api/crm/customers/update',dict(id=a['id'],revision=a['revision'],assigned_to=actor['id']))['customer']
            deal=api(owner,'/api/crm/deals/create',dict(customer_id=a['id'],title='TESTONLY анализ материалов',amount_kopeks=123456,assigned_to=actor['id']))['deal']
            api(employee,'/api/crm/deals/move',dict(id=deal['id'],revision=deal['revision'],stage='negotiation'))
            scoped=api(employee,'/api/crm/workspace');assert [c['id'] for c in scoped['customers']]==[a['id']]
            assert scoped['tasks'] and all(t['assigned_to']==actor['id'] for t in scoped['tasks'])
            api(employee,'/api/base',expected=403)
            api(employee,'/api/crm/customers/update',dict(id=b['id'],revision=b['revision'],notes='steal'),expected=403)
            payment=dict(deal_id=deal['id'],amount_kopeks=123456,paid_at='2026-10-15T18:00:00+03:00',reference='TESTONLY receipt',operation_key=str(uuid.uuid4()))
            api(employee,'/api/crm/payments/record',payment,expected=403)
            api(owner,'/api/crm/payments/record',payment);api(owner,'/api/crm/payments/record',payment)
            ws=api(owner,'/api/crm/workspace');assert ws['analytics']['received_kopeks']==123456
            api(owner,'/api/crm/documents/issuer',ISSUER)
            api(employee,'/api/crm/documents/customer-requisites',dict(deal_id=deal['id'],**REQUISITES))
            request=dict(deal_id=deal['id'],template_id='service_contract',draft=True,operation_key=str(uuid.uuid4()))
            document=api(employee,'/api/crm/documents/generate',request)['document']
            assert api(employee,'/api/crm/documents/generate',request)['document']==document
            raw=api(employee,document['download_url'])
            with zipfile.ZipFile(io.BytesIO(raw)) as z:assert z.testzip() is None;assert b'TESTONLY' in z.read('word/document.xml')
            assert b'crm-root' in api(owner,'/crm')
            assert b'funnel' in api(owner,'/crm-app.js')
            assert b'.workspace' in api(owner,'/crm.css')
            assert len(api(employee,'/api/crm/documents')['documents'])==1
            task=next(t for t in api(employee,'/api/crm/workspace')['tasks'] if t['status']=='open')
            api(employee,'/api/crm/tasks/update',dict(id=task['id'],revision=task['revision'],status='done'))
            docpath=Path('C:/Users/coolf/repustar-parser-panel/evidence/TESTONLY-contract-acceptance.docx');docpath.write_bytes(raw)
            result=dict(data='TESTONLY isolated HTTP acceptance',customer_created=True,manager_scope=True,legacy_api_bypass_denied=True,duplicate_payment_not_counted_twice=True,received_kopeks=ws['analytics']['received_kopeks'],document_bytes=len(raw),document_download_scoped=True,task_completed=True)
        finally:http.shutdown();http.server_close();thread.join();manager.close();store.close()
        store=Store(td);manager=Manager(store);http=make_server(manager,0);thread=threading.Thread(target=http.serve_forever);thread.start();base='http://127.0.0.1:'+str(http.server_port)
        try:
            restored=api(owner,'/api/crm/workspace');assert restored['analytics']['received_kopeks']==123456
            assert api(employee,'/api/crm/documents')['documents'][0]['id']==document['id']
            result['restart_persistence']=True
        finally:http.shutdown();http.server_close();thread.join();manager.close();store.close()
        Path('C:/Users/coolf/repustar-parser-panel/evidence/crm-parent-http-acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':run()
