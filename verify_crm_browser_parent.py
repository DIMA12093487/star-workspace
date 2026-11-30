"""TESTONLY actual browser + actual CRM HTTP; no mocked routes or production data."""
import json,threading,tempfile,io,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from server import Store,Manager,make_server
from crm_core import Core
from test_crm_documents import ISSUER,REQUISITES
OWNER=dict(id='local-owner',role='owner',name='TESTONLY Owner')
ROOT=Path(__file__).parent

def run():
    with tempfile.TemporaryDirectory(prefix='crm-browser-TESTONLY-') as td:
        store=Store(td);manager=Manager(store);http=make_server(manager,0);thread=threading.Thread(target=http.serve_forever);thread.start();base='http://127.0.0.1:'+str(http.server_port)
        errors=[]
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='chrome',headless=True)
                context=browser.new_context(viewport=dict(width=1440,height=1000));page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(base+'/crm');page.locator('[data-view=customers]').click()
                form=page.locator('[data-form=customer-create]');form.locator('[name=name]').fill('TESTONLY Browser Customer');form.locator('[name=notes]').fill('TESTONLY сохранённая заметка')
                with page.expect_response(lambda r:r.url.endswith('/customers/create')) as response:form.locator('button[type=submit]').click()
                customer=response.value.json()['customer'];page.locator('[data-customer="'+customer['id']+'"]').click()
                form=page.locator('[data-form^=deal-create-customer-]');form.locator('[name=title]').fill('TESTONLY browser service');form.locator('[name=amount]').fill('1234,56')
                with page.expect_response(lambda r:r.url.endswith('/deals/create')) as response:form.locator('button[type=submit]').click()
                deal=response.value.json()['deal'];page.locator('[data-view=funnel]').click();form=page.locator('[data-form="deal-move-'+deal['id']+'"]');form.locator('[name=stage]').select_option('contacted')
                with page.expect_response(lambda r:r.url.endswith('/deals/move')) as response:form.locator('button[type=submit]').click()
                assert response.value.json()['deal']['stage']=='contacted'
                page.locator('[data-view=tasks]').click();form=page.locator('[data-form=task-create]');form.locator('[name=title]').fill('TESTONLY browser followup');form.locator('[name=due_at]').fill('2026-10-16T10:00')
                with page.expect_response(lambda r:r.url.endswith('/tasks/create')) as response:form.locator('button[type=submit]').click()
                task=response.value.json()['task']
                with page.expect_response(lambda r:r.url.endswith('/tasks/update')):page.locator('[data-complete="'+task['id']+'"]').click()
                page.locator('[data-view=documents]').click();page.get_by_text('Реквизиты исполнителя — заполнить один раз',exact=True).click();form=page.locator('[data-form=issuer]')
                for key,value in ISSUER.items():form.locator('[name='+key+']').fill(value)
                with page.expect_response(lambda r:r.url.endswith('/documents/issuer')):form.locator('button[type=submit]').click()
                form=page.locator('[data-form=customer-requisites]');form.locator('[name=deal_id]').select_option(deal['id'])
                for key,value in REQUISITES.items():form.locator('[name='+key+']').fill(value)
                with page.expect_response(lambda r:r.url.endswith('/documents/customer-requisites')):form.locator('button[type=submit]').click()
                form=page.locator('[data-form=document-generate]');form.locator('[name=deal_id]').select_option(deal['id'])
                with page.expect_response(lambda r:r.url.endswith('/documents/generate')) as response:form.locator('button[type=submit]').click()
                document=response.value.json()['document'];page.get_by_role('link',name='Скачать DOCX').wait_for()
                raw=context.request.get(base+document['download_url']).body()
                with zipfile.ZipFile(io.BytesIO(raw)) as z:assert z.testzip() is None
                page.locator('[data-view=funnel]').click();payment=page.locator('[data-form="payment-'+deal['id']+'"]');payment.locator('..').locator('summary').click();payment.locator('[name=amount]').fill('1234,56');payment.locator('[name=paid_at]').fill('2026-10-15T18:00')
                with page.expect_response(lambda r:r.url.endswith('/payments/record')) as response:payment.locator('button[type=submit]').click()
                assert response.value.status==200
                page.locator('[data-view=analytics]').click();page.locator('svg').first.wait_for();page.screenshot(path=str(ROOT/'evidence/crm-browser-1440.png'),full_page=True)
                for width in (1440,390):
                    page.set_viewport_size(dict(width=width,height=1000));assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),('overflow',width)
                    for view in ('today','customers','funnel','tasks','analytics','documents','access'):
                        page.locator('[data-view='+view+']').click();page.wait_for_timeout(70)
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),('overflow',width,view)
                    page.locator('[data-view=customers]').click()
                    if width==390:page.screenshot(path=str(ROOT/'evidence/crm-browser-390.png'),full_page=True)
                snapshot=context.request.get(base+'/api/crm/workspace').json();assert snapshot['analytics']['received_kopeks']==123456
                assert any(t['id']==task['id'] and t['status']=='done' for t in snapshot['tasks'])
                assert not errors,errors
                result=dict(data='TESTONLY actual browser/HTTP',customer_created=True,deal_created=True,stage_changed=True,task_completed=True,payment_recorded=True,docx_generated=True,docx_downloaded=True,views_checked=7,widths=[1440,390],javascript_errors=errors,no_overflow=True)
                (ROOT/'evidence/crm-parent-browser-acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result))
                context.close();browser.close()
        finally:http.shutdown();http.server_close();thread.join();manager.close();store.close()
if __name__=='__main__':run()
