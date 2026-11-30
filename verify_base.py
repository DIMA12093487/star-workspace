"""Finite real authorized read + isolated staging/browser verification, no deployment."""
import json, tempfile, threading, sqlite3
from http.client import HTTPConnection
from pathlib import Path
from collections import Counter
import server

ROOT=Path(__file__).resolve().parent
PRIVATE=ROOT/'.private/base-verification'

def main():
    PRIVATE.mkdir(parents=True,exist_ok=True)
    proof=dict(data='real_authorized_google_snapshot_in_isolated_temporary_workspace',google_writes=0,messages=0,production_history_modified=False,errors=[],widths=[])
    with tempfile.TemporaryDirectory(prefix='repustar-base-') as directory:
        store=server.Store(directory); manager=server.Manager(store); http=server.make_server(manager,0)
        thread=threading.Thread(target=http.serve_forever); thread.start()
        origin='http://127.0.0.1:'+str(http.server_port)
        def request(path,body=None):
            conn=HTTPConnection('127.0.0.1',http.server_port,timeout=60)
            headers={} if body is None else {'Origin':origin,'X-Repustar-Request':'1','Content-Type':'application/json'}
            try:
                conn.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers)
                response=conn.getresponse(); return response.status,json.loads(response.read())
            finally: conn.close()
        try:
            assert request('/api/base')[1]['state']=='missing'
            status,snap=request('/api/base/refresh',{})
            assert status==200 and snap['state']=='ready', 'authorized read unavailable; sanitized status '+str(status)
            assert request('/api/base')[1]==snap
            rows=snap['rows']; assert rows and snap['row_count']==len(rows)
            (PRIVATE/'verified-mirror.json').write_text(json.dumps(snap,ensure_ascii=False),encoding='utf-8')
            proof.update(row_count=len(rows),unique_business_identities=len({r['identity'] for r in rows}),source_status_counts=dict(Counter(r['source_status'] for r in rows)),source_refreshed_at=snap['refreshed_at'],with_source_rating=sum(r['rating'] is not None for r in rows),with_source_phone=sum(bool(r['phones']) for r in rows),with_source_email_field=sum(bool(r['emails']) for r in rows))
            client=next(r for r in rows if r['source_status']=='Клиент'); lead=next(r for r in rows if r['source_status']=='Лид' and r['identity']!=client['identity'])
            selected=[client['key'],lead['key']]
            assert request('/api/base/import',{'keys':selected+['invalid']})[0]==400
            assert request('/api/leads')[1]==[]
            status,imported=request('/api/base/import',{'keys':selected}); assert status==200 and imported['imported']==2
            assert request('/api/leads')[1]==store.leads()
            assert all(l['stage']=='hold' and l['new_customer'] is False and l['history']==[] for l in store.leads())
            repeat=request('/api/base/import',{'keys':selected})[1]; assert repeat['imported']==0 and repeat['duplicates']==2
            assert request('/api/base')[1]==snap
            proof.update(isolated_imported=imported['imported'],isolated_repeat_duplicates=repeat['duplicates'],isolated_lead_count=len(store.leads()),existing_client_not_new_win=True)
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='chrome',headless=True)
                try:
                    for width in (1440,390):
                        page=browser.new_page(viewport=dict(width=width,height=960)); posts=[]
                        page.on('pageerror',lambda exc:proof['errors'].append(type(exc).__name__))
                        page.on('request',lambda req:posts.append(req.url) if req.method=='POST' else None)
                        page.goto(origin,wait_until='networkidle'); page.locator('#nav-base').click(); page.locator('#base-rows tr').first.wait_for()
                        assert page.locator('#base-rows tr').count()==len(rows)
                        assert not posts, 'navigation must not contact Google or mutate state'
                        page.locator('#base-status').select_option('Клиент'); assert page.locator('#base-rows tr').count()==proof['source_status_counts']['Клиент']
                        page.locator('#base-query').fill('no such TESTONLY query'); assert page.locator('#base-rows tr').count()==0
                        page.locator('#base-reset').click(); assert page.locator('#base-rows tr').count()==len(rows)
                        page.locator('#base-rating-max').fill('4.2'); expected=sum(r['rating'] is not None and r['rating']<=4.2 for r in rows)
                        assert page.locator('#base-rows tr').count()==expected
                        page.locator('#base-reset').click(); page.locator('#base-contact').select_option('without')
                        assert page.locator('#base-rows tr').count()==sum(not r['phones'] and not r['emails'] for r in rows)
                        page.locator('#base-reset').click()
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), 'page overflow '+str(width)
                        # Screenshots redact contacts, never publish the private base wholesale.
                        page.screenshot(path=str(PRIVATE/('base-'+str(width)+'.png')),full_page=False,mask=[page.locator('#base-rows td:nth-child(4)')])
                        page.locator('#base-rows tr').first.get_by_role('button',name='Подробнее').click()
                        assert page.locator('#drawer-content').inner_text().count('не новая проверка')>=1
                        assert page.locator('#qualification-form').count()==0
                        assert page.locator('#drawer').evaluate('(e)=>e.scrollWidth<=e.clientWidth'), 'drawer overflow'
                        page.locator('#close-drawer').click()
                        # A genuine explicit click imports a trusted cached real row; duplicate is expected.
                        target=next(i for i,r in enumerate(rows) if r['key']==selected[0]); page.locator('#base-rows tr').nth(target).locator('input').check()
                        with page.expect_response(lambda r:r.url.endswith('/api/base/import')) as result:
                            page.locator('#base-import').click()
                        assert result.value.json()['duplicates']==1
                        page.wait_for_function('()=>!document.querySelector("#base-refresh").disabled')
                        page.reload(wait_until='networkidle'); page.locator('#nav-base').click(); page.locator('#base-rows tr').first.wait_for()
                        assert page.locator('#base-rows tr').count()==len(rows)
                        proof['widths'].append(dict(width=width,rows=len(rows),filters=True,source_details=True,explicit_import_duplicate=True,no_page_overflow=True,no_drawer_overflow=True))
                        page.close()
                finally: browser.close()
            assert not proof['errors']
            db=sqlite3.connect(Path(directory)/'workspace.sqlite3')
            try: assert db.execute('SELECT COUNT(*) FROM leads').fetchone()[0]==2
            finally: db.close()
        finally:
            http.shutdown(); http.server_close(); thread.join(5); manager.close(); store.close()
            proof['server_stopped']=not thread.is_alive()
            (ROOT/'evidence/base-live.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
