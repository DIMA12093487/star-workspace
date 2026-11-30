"""TESTONLY browser/HTTP acceptance for source rows in funnel and analytics."""
import tempfile,threading
from playwright.sync_api import sync_playwright
from server import Store,Manager,make_server
from crm_core import Core
from test_crm_report_history import batch,OWNER

def run():
 with tempfile.TemporaryDirectory(prefix='crm-reports-TESTONLY-') as td:
  store=Store(td);core=Core(store);c=core.execute('customer.create',{'name':'TESTONLY'},OWNER)['customer'];manager=Manager(store);http=make_server(manager,0);t=threading.Thread(target=http.serve_forever);t.start();base='http://127.0.0.1:'+str(http.server_port)
  try:
   with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True)
    try:
     page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
     r=page.request.post(base+'/api/crm/reports/import',data=batch(c['id']),headers={'Origin':base,'X-Repustar-Request':'1'});assert r.status==200,r.text()
     page.goto(base+'/crm');page.locator('[data-view=funnel]').click();page.get_by_role('button',name='Заказы из отчётов · 1',exact=True).click();page.get_by_text('Отзывы из отчёта · 2',exact=True).click();assert page.get_by_text('TESTONLY review 0',exact=True).is_visible();assert page.get_by_text('TESTONLY review 1',exact=True).is_visible()
     page.locator('[data-view=analytics]').click();page.get_by_text('История отзывов из отчётов',exact=True).wait_for();assert page.get_by_text('ЗОВ #1 · 2',exact=True).is_visible()
     for width in (1440,390):page.set_viewport_size({'width':width,'height':1000});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
     assert not errors,errors;assert core.snapshot(OWNER)['analytics']['received_kopeks']==0
     print('TESTONLY: imported rows visible inside monthly funnel order and analytics; no revenue fabricated; no JS errors; widths 1440/390 OK')
    finally:browser.close()
  finally:http.shutdown();http.server_close();t.join();manager.close();store.close()
if __name__=='__main__':run()
