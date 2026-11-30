"""TESTONLY: an own price save must not stale an unrelated pending stage draft."""
import tempfile,threading
from playwright.sync_api import sync_playwright
from server import Store,Manager,make_server
from crm_core import Core
OWNER={'id':'local-owner','name':'TESTONLY','role':'owner'}
def run():
 with tempfile.TemporaryDirectory(prefix='crm-stage-TESTONLY-') as td:
  store=Store(td);core=Core(store);c=core.execute('customer.create',{'name':'TESTONLY'},OWNER)['customer'];deal=core.execute('deal.create',{'customer_id':c['id'],'title':'TESTONLY'},OWNER)['deal'];manager=Manager(store);http=make_server(manager,0);t=threading.Thread(target=http.serve_forever);t.start();base='http://127.0.0.1:'+str(http.server_port)
  try:
   with sync_playwright() as p:
    b=p.chromium.launch(channel='chrome',headless=True)
    try:
     page=b.new_page();page.goto(base+'/crm');page.locator('[data-view=funnel]').click();move=page.locator('[data-form="deal-move-'+deal['id']+'"]');move.locator('[name=stage]').select_option('contacted');page.get_by_text('Изменить заказ и стоимость',exact=True).click();edit=page.locator('[data-form="deal-edit-'+deal['id']+'"]');edit.locator('[name=amount]').fill('8000')
     with page.expect_response(lambda r:r.url.endswith('/deals/update')) as response:edit.locator('[type=submit]').click()
     assert response.value.status==200
     page.wait_for_function("() => !document.querySelector('button[type=submit]:disabled')")
     with page.expect_response(lambda r:r.url.endswith('/deals/move')) as response:page.locator('[data-form="deal-move-'+deal['id']+'"] [type=submit]').click()
     assert response.value.status==200,('own save made stage stale',response.value.status,response.value.json())
     assert core.snapshot(OWNER)['deals'][0]['stage']=='contacted';assert core.snapshot(OWNER)['deals'][0]['amount_kopeks']==800000
     print('TESTONLY 8000 price save -> pending stage: OK')
     page.locator('[data-form="deal-move-'+deal['id']+'"] [name=stage]').select_option('paid')
     page.locator('[data-form="deal-move-'+deal['id']+'"] [type=submit]').click()
     confirm=page.locator('[data-form="confirm-payment-'+deal['id']+'"]');confirm.wait_for(timeout=4000)
     assert core.snapshot(OWNER)['analytics']['received_kopeks']==0,'merely selecting paid fabricated payment'
     confirm.locator('[name=confirmed]').check()
     with page.expect_response(lambda r:r.url.endswith('/payments/record')) as response:confirm.locator('[type=submit]').click()
     assert response.value.status==200,response.value.json()
     page.wait_for_function("() => !document.querySelector('button[type=submit]:disabled')")
     current=core.snapshot(OWNER);assert current['deals'][0]['stage']=='paid';assert current['analytics']['received_kopeks']==800000
     print('TESTONLY paid requires explicit confirmation; 8000 recorded once: OK')
     page.locator('[data-form="deal-move-'+deal['id']+'"] [name=stage]').select_option('negotiation')
     current=core.snapshot(OWNER)['deals'][0];core.execute('deal.update',{'id':deal['id'],'revision':current['revision'],'title':'TESTONLY remote edit'},OWNER)
     with page.expect_response(lambda r:r.url.endswith('/deals/move')) as response:page.locator('[data-form="deal-move-'+deal['id']+'"] [type=submit]').click()
     assert response.value.status==409,'genuine concurrent edits must still conflict'
     print('TESTONLY unrelated remote edit remains protected by 409: OK')
    finally:b.close()
  finally:http.shutdown();http.server_close();t.join();manager.close();store.close()
if __name__=='__main__':run()
